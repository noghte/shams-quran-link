# /// script
# requires-python = ">=3.10"
# dependencies = ["huggingface-hub>=1,<2", "pyarrow>=18", "python-dotenv>=1", "requests>=2.32"]
# ///
"""Extract Moulavi verses by keyword groups and screen the remaining verses with Jev.

Run: uv run filter_moulavi.py
Override the plan's keyword groups: uv run filter_moulavi.py --group اشاره تلمیح --group قرآن قرآنی
Use --keywords-only for the original free filter. Jev decisions resume from pilot-output/.
The UTF-8 CSV keeps source columns in order. Decode hemistichs with json.loads.
"""
import argparse
import csv
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
from pathlib import Path

import pyarrow.dataset as ds
from dotenv import load_dotenv
from huggingface_hub import HfFileSystem

from jev import JEV, QUESTION, decisions, http

ROOT = Path(__file__).resolve().parent
DATASET = 'armanj/ganjoor-commentary'
COMMIT = 'de659ae49905e6f1beeb520d9b5ce8685b158ce0'
DEFAULT_GROUPS = [('اشاره', 'تلمیح'), ('قرآن', 'قرآنی'), ('ارجاع', 'قرآن')]
PERSIAN = str.maketrans({'ي': 'ی', 'ك': 'ک', 'ـ': None})
CHOICES = {'yes': 'A specific Quranic quotation, paraphrase, image, or episode is discernible.',
           'no': 'No specific Quranic allusion is discernible, or the evidence is only generic.'}
BATCH_SIZE = 64
WORKERS = 8


def tokens(text):
    normalized = unicodedata.normalize('NFC', text or '').translate(PERSIAN)
    unmarked = ''.join(c for c in normalized if unicodedata.category(c) != 'Mn')
    return re.findall(r'[^\W_]+', unmarked)


def keyword_groups(groups):
    result = []
    for group in groups:
        terms = [tokens(term) for term in group]
        if not terms or any(len(term) != 1 for term in terms):
            raise ValueError('Each group needs one or more single-word terms.')
        result.append({term[0] for term in terms})
    if not result:
        raise ValueError('At least one keyword group is required.')
    return result


def couplet_key(row):
    return f"{row['poem_id']}:{row['couplet_index']}"


def classify(rows):
    questions = {}
    for row in rows:
        target = json.dumps({k: row[k] for k in ('hemistichs', 'meaning')}, ensure_ascii=False)
        questions[couplet_key(row)] = {'type': 'choice', 'instructions': f'{QUESTION}\n{target}',
                                       'criteria': CHOICES}
    with http() as session:
        result = decisions(session, 'Independent couplets by Moulavi. Judge only the text in each question.',
                           questions)
    answers = result['answers']
    if answers.keys() != questions.keys():
        raise ValueError('Jev returned missing or unexpected couplet keys')
    records = []
    for key, answer in answers.items():
        choice = answer.get('choice')
        if answer.get('type') != 'choice' or choice not in CHOICES:
            raise ValueError(f'Invalid Jev decision for {key}')
        probability = answer['probabilities']['yes']
        if type(probability) not in (int, float) or not 0 <= probability <= 1:
            raise ValueError(f'Invalid Jev probability for {key}')
        records.append((key, choice, probability))
    return records, result['usage']['cost']


def screen_remaining(rows, checkpoint):
    # The cache is valid only for this immutable input, model, and question format.
    signature = hashlib.sha256(json.dumps([COMMIT, JEV, QUESTION, CHOICES, 'per-question-v1']).encode()).hexdigest()
    checkpoint.parent.mkdir(parents=True, exist_ok=True)
    with checkpoint.with_suffix('.lock').open('a') as lock, closing(sqlite3.connect(checkpoint)) as db:
        fcntl.flock(lock, fcntl.LOCK_EX)
        db.execute('CREATE TABLE IF NOT EXISTS scores (run TEXT, key TEXT, choice TEXT, probability REAL, '
                   'PRIMARY KEY(run, key))')
        scores = {key: (choice, prob) for key, choice, prob in db.execute(
            'SELECT key, choice, probability FROM scores WHERE run=?', (signature,))}
        missing = [r for r in rows if couplet_key(r) not in scores]
        if missing and not os.getenv('OPENROUTER_API_KEY'):
            raise ValueError('Missing OPENROUTER_API_KEY')
        print(f'Jev: {len(rows):,} eligible, {len(missing):,} pending.', flush=True)
        completed = 0
        cost = 0.0
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            for start in range(0, len(missing), BATCH_SIZE * WORKERS):
                window = missing[start:start + BATCH_SIZE * WORKERS]
                jobs = [pool.submit(classify, window[i:i + BATCH_SIZE]) for i in range(0, len(window), BATCH_SIZE)]
                error = None
                for future in as_completed(jobs):
                    try:
                        records, charge = future.result()
                    except Exception as exc:
                        error = exc
                        continue
                    with db:
                        db.executemany('INSERT INTO scores VALUES (?, ?, ?, ?)',
                                       [(signature, *record) for record in records])
                    scores.update({key: (choice, prob) for key, choice, prob in records})
                    completed += len(records)
                    cost += charge
                print(f'Jev: {completed:,}/{len(missing):,} new decisions, USD {cost:.6f}', flush=True)
                if error:
                    raise error
        return scores


def export(dataset, groups, output, checkpoint=None):
    eligible = (ds.field('poet') == 'moulavi') & (ds.field('kind') == 'verse')
    rows = dataset.to_table(filter=eligible).to_pylist()
    if len({couplet_key(r) for r in rows}) != len(rows):
        raise ValueError('Duplicate source couplet key')
    keywords = set()
    remaining = []
    for row in rows:
        words = set(tokens(row['meaning']))
        if all(not words.isdisjoint(group) for group in groups):
            keywords.add(couplet_key(row))
        else:
            remaining.append(row)
    scores = screen_remaining(remaining, checkpoint) if checkpoint is not None else {}
    poems = set()
    added = 0
    examples = []
    stream = tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', newline='', dir=output.parent,
                                         prefix=output.name + '.', delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            writer = csv.DictWriter(stream, fieldnames=[*dataset.schema.names, 'dataset_commit',
                                                       'selection_method', 'jev_probability'])
            writer.writeheader()
            for row in rows:
                key = couplet_key(row)
                if key in keywords:
                    method, probability = 'keyword', None
                elif checkpoint is not None and scores[key][0] == 'yes':
                    method, probability = 'jev', scores[key][1]
                    added += 1
                else:
                    continue
                poems.add(row['poem_id'])
                if len(examples) < 3:
                    examples.append((key, ' / '.join(row['hemistichs']), row['meaning']))
                writer.writerow({**row, 'hemistichs': json.dumps(row['hemistichs'], ensure_ascii=False),
                                 'dataset_commit': COMMIT, 'selection_method': method,
                                 'jev_probability': probability})
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    print(f'{len(keywords):,} keyword + {added:,} Jev = {len(keywords) + added:,} matches in '
          f'{len(poems):,} poems from {len(rows):,} Moulavi verse rows. CSV: {output}')
    for key, couplet, meaning in examples:
        print(key, couplet, meaning, sep='\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--group', action='append', nargs='+', metavar='WORD',
                        help='Require any word in this group. Repeat for AND across groups.')
    parser.add_argument('--output', type=Path, default=ROOT / 'moulavi_couplets.csv')
    parser.add_argument('--keywords-only', action='store_true', help='Skip the paid Jev stage.')
    args = parser.parse_args()
    try:
        groups = keyword_groups(args.group or DEFAULT_GROUPS)
    except ValueError as error:
        parser.error(str(error))
    load_dotenv(ROOT / '.env')
    fs = HfFileSystem(token=os.getenv('HF_TOKEN') or False)
    paths = sorted(fs.glob(f'datasets/{DATASET}@{COMMIT}/data/couplets/train-*.parquet'))
    if not paths:
        raise SystemExit('No couplet shards found at the pinned revision.')
    checkpoint = None if args.keywords_only else ROOT / 'pilot-output' / 'moulavi-jev.sqlite3'
    export(ds.dataset(paths, filesystem=fs, format='parquet'), groups, args.output, checkpoint)


if __name__ == '__main__':
    main()
