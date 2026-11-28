"""Enrich the reviewed Shams–Quran citations with Claude Opus 5.5 annotations.

Writes a sidecar under pilot-output/citations/shams/enrichment/ and never edits the
reviewed shams-citations.csv. Quran text and translations always come from that CSV;
the model only classifies and writes short glosses, which the UI labels as AI-generated.

Stages (each cached and resumable):
  taxonomy  one call over all cited verses -> proposed closed vocabulary (taxonomy.json)
  verses    verse-level theme / figure / topic, constrained to the frozen vocabulary
  links     per-poem call: relation type, strength and gloss for every cited couplet

Usage: .venv-enrich/bin/python enrich_opus.py {taxonomy|verses|links} [--limit N] [--workers N]
"""
import argparse
import csv
import difflib
import json
import re
import sqlite3
import sys
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from enum import Enum
from pathlib import Path
from typing import List, Literal

import anthropic
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'pilot-output/citations/shams/shams-citations.csv'
OUT = ROOT / 'pilot-output/citations/shams/enrichment'
DB = ROOT.parent / 'ganjoor_all.s3db'
ENV = ROOT.parent / '.env'
MODEL = 'claude-opus-5-5'
LOCK = threading.Lock()


def api_key():
    for line in ENV.read_text().splitlines():
        name, _, value = line.partition('=')
        if name.strip() == 'ANTHROPIC_API_KEY':
            return value.strip().strip('"\'')
    sys.exit(f'ANTHROPIC_API_KEY not found in {ENV}')


def rows():
    with SOURCE.open(encoding='utf-8', newline='') as f:
        return list(csv.DictReader(f))


def verses_from(rows_):
    verses = {}
    for r in rows_:
        verses.setdefault(r['reference'], dict(name=r['surah_name'], ar=r['arabic'], fa=r['fooladvand']))
    return dict(sorted(verses.items(), key=lambda kv: tuple(map(int, kv[0].split(':')))))


# ---------- poem context from the local Ganjoor snapshot ----------

def norm(s):
    s = re.sub(r'[ً-ْٰـ]', '', s or '')  # harakat, superscript alef, tatweel
    return re.sub(r'[\s‌‏‎]+', '', s.replace('ي', 'ی').replace('ك', 'ک'))


def similar(a, b):
    return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio() >= 0.85


def poem_couplets(con, poem_id):
    lines = con.execute('select position, text from verse where poem_id=? order by vorder', (poem_id,)).fetchall()
    couplets, cur = [], []
    for pos, text in lines:
        if pos == 0 or len(cur) == 2:
            if cur:
                couplets.append(cur)
            cur = []
        cur.append(text)
    if cur:
        couplets.append(cur)
    return couplets


def poem_context(con, poem_id, cited):
    """Return (couplets, ok). ok=False when the snapshot disagrees with the reviewed hemistichs."""
    couplets = poem_couplets(con, int(poem_id))
    for c, hem in cited:
        if c >= len(couplets) or not similar(' '.join(couplets[c]), ' '.join(hem)):
            return None, False
        couplets[c] = list(hem)  # the reviewed wording wins for cited couplets
    return couplets, True


# ---------- usage accounting ----------

USAGE = defaultdict(int)


def track(msg):
    u = msg.usage
    with LOCK:
        USAGE['input'] += u.input_tokens
        USAGE['output'] += u.output_tokens
        USAGE['cache_read'] += u.cache_read_input_tokens or 0
        USAGE['cache_write'] += u.cache_creation_input_tokens or 0
        USAGE['calls'] += 1


def cost():
    return (USAGE['input'] * 4 + USAGE['cache_write'] * 5 + USAGE['cache_read'] * 0.4 + USAGE['output'] * 20) / 1e6


def call(client, system, user, schema, max_tokens=16000, effort='medium'):
    msg = client.beta.messages.parse(
        model=MODEL, max_tokens=max_tokens,
        system=[{'type': 'text', 'text': system, 'cache_control': {'type': 'ephemeral'}}],
        messages=[{'role': 'user', 'content': user}],
        output_format=schema,
        output_config={'effort': effort},
        betas=['server-side-fallback-2026-07-01'], fallbacks='default',
    )
    track(msg)
    if msg.stop_reason == 'refusal':
        raise RuntimeError(f'refusal: {msg.stop_details}')
    if msg.stop_reason == 'max_tokens':
        raise RuntimeError('max_tokens reached')
    return msg.parsed_output


def append_jsonl(path, obj):
    with LOCK, path.open('a', encoding='utf-8') as f:
        f.write(json.dumps(obj, ensure_ascii=False) + '\n')


def read_jsonl(path):
    if not path.exists():
        return {}
    out = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        obj = json.loads(line)
        out[obj['id']] = obj
    return out


# ---------- stage 1: taxonomy ----------

class Category(BaseModel):
    key: str = Field(description='snake_case English identifier')
    en: str = Field(description='Short English label (1-3 words)')
    fa: str = Field(description='Short Persian label')
    description: str = Field(description='One sentence: what belongs in this category')


class Taxonomy(BaseModel):
    themes: List[Category] = Field(description='12-18 mutually distinct themes covering the cited verses')
    figures: List[Category] = Field(description='Prophets, people, angels or narrative episodes the verses refer to, each used by at least two verses where possible')


TAXONOMY_SYSTEM = """You are a scholar of the Quran and of Rumi's Divan-e Shams. You design compact, \
non-overlapping classification vocabularies for a research visualization that links Quran verses to \
Shams couplets. Categories must be useful as colour facets: few enough to tell apart (12-18 themes), \
broad enough that most categories hold several verses, and phrased in the vocabulary of Quranic studies \
and Persian mysticism rather than modern jargon."""


def stage_taxonomy(client, data):
    lines = '\n'.join(f"{ref} ({v['name']}): {v['ar']} | {v['fa']}" for ref, v in data.items())
    user = (f'Here are all {len(data)} Quran verses that Rumi cites in the Divan-e Shams.\n\n{lines}\n\n'
            'Propose (1) a theme vocabulary and (2) a figure/story vocabulary. Include a "none" figure '
            'key for verses that refer to no person or episode.')
    tax = call(client, TAXONOMY_SYSTEM, user, Taxonomy, max_tokens=16000, effort='high')
    path = OUT / 'taxonomy.proposed.json'
    path.write_text(json.dumps(tax.model_dump(), ensure_ascii=False, indent=2) + '\n')
    print(f'Wrote {path}. Review it, then copy to taxonomy.json to freeze the vocabulary.')


def load_taxonomy():
    path = OUT / 'taxonomy.json'
    if not path.exists():
        sys.exit('Freeze the vocabulary first: review taxonomy.proposed.json and save it as taxonomy.json')
    return json.loads(path.read_text())


# ---------- stage 2: verses ----------

def stage_verses(client, data, limit, workers):
    tax = load_taxonomy()
    Theme = Enum('Theme', {t['key']: t['key'] for t in tax['themes']}, type=str)
    Figure = Enum('Figure', {t['key']: t['key'] for t in tax['figures']}, type=str)

    class VerseNote(BaseModel):
        ref: str
        themes: List[Theme] = Field(description='1-2 themes, most central first')
        figure: Figure
        topic_en: str = Field(description='What the verse is about in at most 8 English words; do not translate it')
        topic_fa: str = Field(description='Same in at most 8 Persian words')

    class VerseBatch(BaseModel):
        verses: List[VerseNote]

    vocab = json.dumps(tax, ensure_ascii=False, indent=1)
    system = TAXONOMY_SYSTEM + '\n\nUse only this frozen vocabulary:\n' + vocab
    path = OUT / 'verses.jsonl'
    done = read_jsonl(path)
    todo = [r for r in data if r not in done][:limit]
    chunks = [todo[i:i + 30] for i in range(0, len(todo), 30)]

    def run(chunk):
        lines = '\n'.join(f"{r} ({data[r]['name']}): {data[r]['ar']} | {data[r]['fa']}" for r in chunk)
        out = call(client, system, f'Classify each of these verses. Return one entry per ref.\n\n{lines}', VerseBatch)
        got = {v.ref: v for v in out.verses}
        for r in chunk:
            if r in got:
                append_jsonl(path, {'id': r, **got[r].model_dump(mode='json', exclude={'ref'})})
        return len(got)

    with ThreadPoolExecutor(workers) as pool:
        for fut in as_completed([pool.submit(run, c) for c in chunks]):
            print(f'verses +{fut.result()}  cost ${cost():.2f}', flush=True)


# ---------- stage 3: links ----------

class LinkNote(BaseModel):
    couplet: int = Field(description='couplet index exactly as given')
    ref: str = Field(description='surah:ayah exactly as given')
    relation: Literal['quotation', 'paraphrase', 'allusion', 'thematic'] = Field(
        description='quotation: Arabic wording of the verse appears; paraphrase: the verse is rendered in Persian; '
                    'allusion: refers to the story, figure or image of the verse without its wording; '
                    'thematic: shares the idea only')
    strength: Literal['strong', 'moderate', 'weak'] = Field(description='How unmistakably the couplet points to this specific verse')
    gloss_fa: str = Field(description='One Persian sentence (max 30 words): how the couplet uses or transforms the verse')
    gloss_en: str = Field(description='The same in one English sentence (max 30 words)')


class PoemNote(BaseModel):
    poem_theme_en: str = Field(description='Main theme of the whole poem in at most 10 English words')
    poem_theme_fa: str = Field(description='Same in at most 10 Persian words')
    links: List[LinkNote]


LINK_SYSTEM = """You annotate Quranic intertextuality in Rumi's Divan-e Shams for a scholarly \
visualization. Each citation below was already verified by human review; do not second-guess whether \
it exists. Your job is to characterise it: what kind of borrowing it is, how unmistakable it is, and \
in one sentence how Rumi turns the verse to his own purpose in the poem. Write the Persian gloss in \
clear contemporary Persian. Never quote or retranslate the Quran verse itself; refer to it by its idea."""


def stage_links(client, all_rows, data, limit, workers):
    path = OUT / 'links.jsonl'
    done = read_jsonl(path)
    by_poem = defaultdict(list)
    for r in all_rows:
        by_poem[r['poem_id']].append(r)
    todo = [p for p in by_poem if f'p:{p}' not in done][:limit]
    con = sqlite3.connect(f'file:{DB}?mode=ro', uri=True, check_same_thread=False)
    mismatches = []

    def run(pid):
        group = by_poem[pid]
        cited = sorted({(int(r['couplet_index']), tuple(json.loads(r['hemistichs']))) for r in group})
        with LOCK:
            couplets, ok = poem_context(con, pid, cited)
        if ok:
            poem = '\n'.join(f'[{i}] ' + ' / '.join(c) for i, c in enumerate(couplets))
        else:
            mismatches.append(pid)
            poem = '\n'.join(f'[{c}] ' + ' / '.join(h) for c, h in cited) + '\n(full poem unavailable; cited couplets only)'
        cites = '\n'.join(
            f"- couplet [{r['couplet_index']}] ↔ {r['reference']} ({r['surah_name']}): {r['arabic']} | "
            f"{r['fooladvand']} | verified overlapping words: {r['verified_span']}" for r in group)
        user = f"Poem ({group[0]['url']}):\n{poem}\n\nVerified citations:\n{cites}\n\nAnnotate every citation."
        out = call(client, LINK_SYSTEM, user, PoemNote)
        expected = {(int(r['couplet_index']), r['reference']) for r in group}
        got = {(l.couplet, l.ref): l for l in out.links}
        missing = expected - set(got)
        if missing:
            raise RuntimeError(f'poem {pid}: missing {missing}')
        append_jsonl(path, {'id': f'p:{pid}', 'context': 'full_poem' if ok else 'couplets_only',
                            'theme_en': out.poem_theme_en, 'theme_fa': out.poem_theme_fa,
                            'links': [got[k].model_dump() for k in sorted(expected)]})
        return pid

    failures = []
    with ThreadPoolExecutor(workers) as pool:
        futs = {pool.submit(run, p): p for p in todo}
        for i, fut in enumerate(as_completed(futs), 1):
            try:
                fut.result()
            except Exception as e:  # keep going; failures are retried on the next run
                failures.append((futs[fut], repr(e)[:200]))
            if i % 10 == 0 or i == len(todo):
                print(f'links {i}/{len(todo)}  failures {len(failures)}  cost ${cost():.2f}', flush=True)
    for f in failures:
        print('FAILED', *f)
    print(f'{len(mismatches)} poems used couplets-only context (snapshot mismatch)')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('stage', choices=['taxonomy', 'verses', 'links'])
    ap.add_argument('--limit', type=int, default=10**9)
    ap.add_argument('--workers', type=int, default=8)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    client = anthropic.Anthropic(api_key=api_key(), max_retries=4)
    all_rows = rows()
    data = verses_from(all_rows)
    if args.stage == 'taxonomy':
        stage_taxonomy(client, data)
    elif args.stage == 'verses':
        stage_verses(client, data, args.limit, args.workers)
    else:
        stage_links(client, all_rows, data, args.limit, args.workers)
    print(json.dumps(dict(USAGE)), f'≈ ${cost():.2f}')


if __name__ == '__main__':
    main()
