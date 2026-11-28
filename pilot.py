# /// script
# requires-python = ">=3.10"
# dependencies = ["huggingface-hub>=1,<2", "pyarrow>=18", "openai>=1.100,<3", "python-dotenv>=1", "requests>=2.32", "pydantic>=2,<3"]
# ///
"""Four-couplet Quran allusion pilot. Run with uv run pilot.py COMMAND.

select   Download the pinned sample and preview it without inference.
propose  Screen with Jev, identify with OpenAI, fetch and check the verse.
review   Show the evidence, or record a human decision with KEY approve|reject.
apply    Export only explicitly approved meaning changes to approved.jsonl.

State and output live in pilot-output/ beside this script. Repeating propose
resumes the same run. The proposed field is always a draft until reviewed.
"""
import argparse
import fcntl
import hashlib
import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Literal

import openai
import pyarrow.compute as pc
import pyarrow.parquet as pq
import requests
from dotenv import load_dotenv
from huggingface_hub import HfFileSystem
from openai import OpenAI
from pydantic import BaseModel, Field
from jev import JEV, QUESTION, decisions, http

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'pilot-output'
DATASET = 'armanj/ganjoor-commentary'
COMMIT = 'de659ae49905e6f1beeb520d9b5ce8685b158ce0'
# These keys share a row group in this immutable revision.
SHARD = 'data/couplets/train-00001.parquet'
GROUP = 84
KEYS = [(7893, 25), (7992, 1), (8001, 8), (7893, 5)]
MODEL = 'gpt-5.4'
CUTOFF = 0.2
QURAN = 'https://api.alquran.cloud/v1'
AR, FA = 'quran-uthmani', 'fa.fooladvand'


def dump(value):
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)


def write(path, content):
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(content, encoding='utf-8')
    temp.replace(path)


def sample():
    fs = HfFileSystem(token=os.getenv('HF_TOKEN') or False)
    path = f'datasets/{DATASET}@{COMMIT}/{SHARD}'
    with fs.open(path, block_size=65536) as stream:
        table = pq.ParquetFile(stream).read_row_group(GROUP)
    subset = table.filter(pc.and_(pc.equal(table['poet'], 'moulavi'), pc.equal(table['kind'], 'verse')))
    subset = subset.filter(pc.is_in(subset['poem_id'], value_set=pc.unique([p for p, _ in KEYS])))
    selected = {}
    for row in subset.to_pylist():
        key = row['poem_id'], row['couplet_index']
        if key in KEYS:
            if key in selected:
                raise ValueError(f'Duplicate couplet {key}')
            selected[key] = row
    if set(selected) != set(KEYS):
        raise ValueError(f'Pinned sample is missing {set(KEYS) - selected.keys()}')
    return [selected[k] for k in KEYS]


class Match(BaseModel):
    decision: Literal['candidate', 'ambiguous', 'none']
    span: str
    surah: int | None = Field(ge=1, le=114)
    ayah: int | None = Field(ge=1, le=286)
    alternatives: list[str]
    reason: str


class Reading(BaseModel):
    decision: Literal['supported', 'ambiguous', 'none']
    prose: str
    reason: str


def infer(client, prompt, stage, payload, schema):
    response = client.beta.chat.completions.parse(
        model=MODEL, messages=[{'role': 'system', 'content': prompt},
                               {'role': 'user', 'content': f'{stage}\n{dump(payload)}'}],
        response_format=schema, reasoning_effort='medium', max_completion_tokens=3200, store=False)
    message = response.choices[0].message
    if not message.parsed:
        raise ValueError(message.refusal or 'No structured model output')
    return {**message.parsed.model_dump(), 'usage': response.usage.model_dump(),
            'model': response.model}


def screen(session, target):
    result = decisions(session, target, {'allusion': {'type': 'noul', 'instructions': QUESTION}})
    answer = result['answers']['allusion']
    score = answer['noul']
    if answer['type'] != 'noul' or type(score) not in (float, int) or not 0 <= score <= 1:
        raise ValueError('Invalid Jev probability')
    return {'probability': score, 'model': result['model'], 'usage': result['usage']}


def get_data(session, url):
    response = session.get(url, timeout=35)
    response.raise_for_status()
    body = response.json()
    if body['code'] != 200 or body['status'] != 'OK':
        raise ValueError('Quran API returned an unsuccessful payload')
    return body['data']


def verify_source(data, surah, ayah):
    if len(data) != 2 or {x['edition']['identifier'] for x in data} != {AR, FA}:
        raise ValueError('Quran edition mismatch')
    for item in data:
        if (item['surah']['number'], item['numberInSurah']) != (surah, ayah):
            raise ValueError('Quran verse coordinates mismatch')
        if not item['text'].strip():
            raise ValueError('Empty Quran source text')
    return {x['edition']['identifier']: x for x in data}


def render(reading, source):
    ar, fa = source[AR], source[FA]
    if reading['decision'] != 'supported' or not reading['prose'].strip():
        raise ValueError('Missing supported reading')
    number = str(ar['numberInSurah']).translate(str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹'))
    name = ar['surah']['name'].removeprefix('سُورَةُ ')
    return (f"{reading['prose'].strip()}\n(سورهٔ {name}، آیهٔ {number}) "
            f"«{ar['text']}»\nترجمهٔ {fa['edition']['name']}: «{fa['text']}»")


def process(state, entry, client, session, prompt, save):
    row = entry['row']
    target = {k: row[k] for k in ('poet', 'poet_name', 'full_title', 'hemistichs', 'meaning')}
    if 'screen' not in entry:
        entry['screen'] = screen(session, target)
        save()
    if entry['screen']['probability'] < CUTOFF:
        return 'screened_out'
    if 'match' not in entry:
        match = infer(client, prompt, 'Identify', target, Match)
        if match['decision'] == 'candidate':
            if not match['surah'] or not match['ayah'] or match['alternatives']:
                raise ValueError('Candidate must identify one verse')
            if not match['span'].strip() or not any(match['span'] in h for h in row['hemistichs']):
                raise ValueError('Supporting span is absent from the couplet')
        entry['match'] = match
        save()
    match = entry['match']
    if match['decision'] != 'candidate':
        return match['decision']
    surah, ayah = match['surah'], match['ayah']
    url = f'{QURAN}/ayah/{surah}:{ayah}/editions/{AR},{FA}'
    if url not in state['sources']:
        data = get_data(session, url)
        verify_source(data, surah, ayah)
        state['sources'][url] = data
        save()
    entry['source_url'] = url
    source = verify_source(state['sources'][url], surah, ayah)
    reading = infer(client, prompt, 'Verify and explain', {
        'couplet': target, 'candidate': {k: match[k] for k in ('span', 'surah', 'ayah')},
        'arabic': source[AR]['text'], 'translation': source[FA]['text']}, Reading)
    if reading['decision'] == 'supported':
        entry['proposed'] = render(reading, source)
    entry['reading'] = reading
    return reading['decision']


def propose(state, prompt, save):
    todo = [e for e in state['entries'] if e['status'] in ('pending', 'failed')]
    if not todo:
        return
    for name in ('OPENROUTER_API_KEY', 'OPENAI_API_KEY'):
        if not os.getenv(name):
            raise ValueError(f'Missing {name}')
    with http() as session, OpenAI(api_key=os.environ['OPENAI_API_KEY'], max_retries=2, timeout=60) as client:
        if 'edition' not in state:
            editions = get_data(session, f'{QURAN}/edition?format=text&language=fa&type=translation')
            state['edition'] = next((e for e in editions if e['identifier'] == FA), None)
            if not state['edition']:
                raise ValueError(f'Missing Persian edition {FA}')
            save()
        for entry in todo:
            try:
                entry['status'] = process(state, entry, client, session, prompt, save)
                entry.pop('error', None)
            except (requests.RequestException, openai.OpenAIError, KeyError, ValueError, TypeError) as exc:
                # Provider messages can echo credentials. Store only safe diagnostics for HTTP errors.
                code = getattr(exc, 'status_code', None) or getattr(getattr(exc, 'response', None), 'status_code', None)
                detail = str(exc) if isinstance(exc, (ValueError, KeyError, TypeError)) else ''
                entry.update(status='failed', error=f'{type(exc).__name__} {code or ""} {detail}'.strip())
                save()
                if code in (401, 402, 403):
                    raise ValueError(f'Provider access failed (HTTP {code}). Run paused.') from None
            save()
            print(entry['key'], entry['status'], entry.get('error', ''), flush=True)


def patch(state, original):
    expected = {(r['poem_id'], r['couplet_index']): r for r in original}
    patches = []
    for entry in state['entries']:
        if entry.get('review') != 'approve':
            continue
        row, match = entry['row'], entry['match']
        key = row['poem_id'], row['couplet_index']
        if key not in expected or expected.pop(key) != row or entry['status'] != 'supported':
            raise ValueError(f'Stale, duplicate or ineligible patch {key}')
        source = verify_source(state['sources'][entry['source_url']], match['surah'], match['ayah'])
        new = render(entry['reading'], source)
        if new != entry['proposed']:
            raise ValueError(f'Proposal differs from reviewed evidence for {key}')
        if new != row['meaning']:
            patches.append({'dataset_commit': COMMIT, 'poem_id': key[0], 'couplet_index': key[1],
                            'old_meaning': row['meaning'], 'new_meaning': new})
    return patches


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    for action in ('select', 'propose', 'apply'):
        commands.add_parser(action)
    review = commands.add_parser('review')
    review.add_argument('key', nargs='?', help='poem_id:couplet_index')
    review.add_argument('decision', nargs='?', choices=['approve', 'reject'])
    args = parser.parse_args()
    load_dotenv(ROOT / '.env')
    OUT.mkdir(exist_ok=True)
    prompt = (ROOT / 'prompt.txt').read_text(encoding='utf-8')
    config = dict(dataset=DATASET, revision=COMMIT, split='couplets/train', poet='moulavi', kind='verse',
                  keys=[list(k) for k in KEYS], screen_model=JEV, screen_question=QUESTION, cutoff=CUTOFF,
                  model=MODEL, editions=[AR, FA], translation_terms='https://tanzil.net/trans/',
                  prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest())
    path = OUT / 'review.json'
    with (OUT / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if path.exists():
            state = json.loads(path.read_text(encoding='utf-8'))
            if state['config'] != config:
                raise ValueError('Run settings changed. Move the existing pilot-output directory before starting another run.')
        else:
            if args.command != 'select':
                raise ValueError('Run select first')
            entries = [dict(key=f"{r['poem_id']}:{r['couplet_index']}", row=r, status='pending') for r in sample()]
            state = dict(config=config, entries=entries, sources={})

        def save():
            write(path, dump(state) + '\n')

        if args.command == 'select':
            save()
            for e in state['entries']:
                print(e['key'], ' / '.join(e['row']['hemistichs']), e['row']['meaning'], sep='\n')
        elif args.command == 'propose':
            propose(state, prompt, save)
        elif args.command == 'review':
            entries = [e for e in state['entries'] if not args.key or e['key'] == args.key]
            if not entries:
                raise ValueError('Unknown couplet key')
            for e in entries:
                if args.decision:
                    if e['status'] != 'supported':
                        raise ValueError('Only supported proposals can receive an editorial decision')
                    e['review'] = args.decision
                    save()
                row = e['row']
                print(e['key'], e['status'], e.get('review', ''), row['url'])
                print(row['full_title'], ' / '.join(row['hemistichs']), sep='\n')
                print('معنی فعلی —', row['meaning'])
                if row['human_meaning']:
                    print('معنی انسانی —', row['human_meaning'])
                if 'match' in e:
                    print('شاهد —', e['match']['span'], e['match']['reason'])
                if 'reading' in e:
                    print('ارزیابی —', e['reading']['reason'])
                if 'proposed' in e:
                    print('معنی پیشنهادی —', e['proposed'])
                elif 'source_url' in e:
                    for item in state['sources'][e['source_url']]:
                        print(item['edition']['name'], item['text'])
                if 'source_url' in e:
                    print(e['source_url'])
                if 'error' in e:
                    print(e['error'])
                print()
        else:
            accepted = any(e.get('review') == 'approve' for e in state['entries'])
            patches = patch(state, sample() if accepted else [])
            write(OUT / 'approved.jsonl', ''.join(json.dumps(p, ensure_ascii=False) + '\n' for p in patches))
            print(f'{len(patches)} approved changes exported')
        print(f"{len(state['entries'])} couplets, {len({e['row']['poem_id'] for e in state['entries']})} poems",
              dict(Counter(e['status'] for e in state['entries'])))
        return int(args.command == 'propose' and any(e['status'] == 'failed' for e in state['entries']))


if __name__ == '__main__':
    try:
        sys.exit(main())
    except ValueError as error:
        sys.exit(str(error))
