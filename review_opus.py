"""Independent Opus 5.5 accuracy review of the Shams–Quran links and the AI-written annotations.

Stages (cached, resumable, each record stores the model that actually answered):
  blind     per poem: for each cited couplet, pick which of a shuffled, unlabelled candidate set of
            ayahs the couplet cites (cited ayah + neighbours + whole-Quran lexical matches). No glosses
            or prior labels are shown, so the reviewer cannot rubber-stamp.
  calib     the same blind task on known negatives: (a) couplets that human-supervised review rejected,
            with their retrieval shortlist; (b) real links with the cited ayah removed from the candidates.
  written   per poem: fact-check the AI glosses, relation and strength against the ayah text
  verses    per 20 verses: fact-check topic / figure / themes, plus the taxonomy's Persian labels

Usage: .venv-enrich/bin/python review_opus.py {blind|calib|written|verses} [--limit N] [--workers N]
"""
import argparse
import csv
import json
import random
import sqlite3
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Literal, Optional

import anthropic
from pydantic import BaseModel, Field

from audit_shams_accuracy import edition, norm, strip_article
from enrich_opus import DB, api_key, poem_context

from pathlib import Path
ROOT = Path(__file__).resolve().parent
SHAMS = ROOT / 'pilot-output/citations/shams'
ENRICH = SHAMS / 'enrichment'
OUT = ENRICH / 'review'
MODEL = 'claude-opus-5-5'
LOCK = threading.Lock()
USAGE = defaultdict(int)


def strip_basmala(ref, text):
    """The cached Uthmani edition prefixes ayah 1 of surahs 2-114 with the Basmala; Fooladvand does not."""
    toks = text.split()
    if ref.endswith(':1') and ref != '1:1' and [w for t in toks[:4] for w in norm(t)] == ['بسم', 'الله', 'الرحمن', 'الرحیم']:
        return ' '.join(toks[4:])
    return text


def ayah_text(uth, ref):
    return strip_basmala(ref, uth[ref][1])


def call(client, system, user, schema, effort):
    msg = client.beta.messages.parse(
        model=MODEL, max_tokens=16000,
        system=[{'type': 'text', 'text': system, 'cache_control': {'type': 'ephemeral'}}],
        messages=[{'role': 'user', 'content': user}], output_format=schema, output_config={'effort': effort},
        betas=['server-side-fallback-2026-07-01'], fallbacks='default')
    u = msg.usage
    with LOCK:
        USAGE['input'] += u.input_tokens
        USAGE['output'] += u.output_tokens
        USAGE['cache_read'] += u.cache_read_input_tokens or 0
        USAGE['cache_write'] += u.cache_creation_input_tokens or 0
        USAGE['calls'] += 1
    if msg.stop_reason in ('refusal', 'max_tokens'):
        raise RuntimeError(f'{msg.stop_reason}: {msg.stop_details}')
    return msg.parsed_output, msg.model


def cost():
    return (USAGE['input'] * 4 + USAGE['cache_write'] * 5 + USAGE['cache_read'] * 0.4 + USAGE['output'] * 20) / 1e6


def append(path, obj):
    with LOCK, path.open('a', encoding='utf-8') as f:
        f.write(json.dumps(obj, ensure_ascii=False) + '\n')


def done_ids(path):
    return {json.loads(l)['id'] for l in path.read_text(encoding='utf-8').splitlines()} if path.exists() else set()


def run_pool(fn, items, workers, label):
    failures = []
    with ThreadPoolExecutor(workers) as pool:
        futs = {pool.submit(fn, it): it for it in items}
        for i, fut in enumerate(as_completed(futs), 1):
            try:
                fut.result()
            except Exception as e:
                failures.append((str(futs[fut])[:60], repr(e)[:200]))
            if i % 20 == 0 or i == len(items):
                print(f'{label} {i}/{len(items)} failures {len(failures)} cost ${cost():.2f}', flush=True)
    for f in failures:
        print('FAILED', *f)


# ---------------- candidates ----------------

class Corpus:
    def __init__(self):
        self.uth, self.fool, clean = edition('quran-uthmani'), edition('fa.fooladvand'), edition('quran-simple-clean')
        self.order = list(clean)
        self.pos = {r: i for i, r in enumerate(self.order)}
        self.words = {r: {strip_article(w) for w in norm(t)} for r, (_, t) in clean.items()}
        self.compact = {r: ''.join(norm(strip_basmala(r, t))) for r, (_, t) in clean.items()}
        self.index = defaultdict(set)
        for r, ws in self.words.items():
            for w in ws:
                self.index[w].add(r)

    def neighbours(self, ref):
        s = ref.split(':')[0]
        i = self.pos[ref]
        return [self.order[j] for j in (i - 1, i + 1) if 0 <= j < len(self.order) and self.order[j].split(':')[0] == s]

    def lexical(self, hemistichs, span, k=4):
        ws = {strip_article(w) for h in hemistichs for w in norm(h) if len(w) > 2}
        score = defaultdict(int)
        for w in ws:
            hits = self.index.get(w, ())
            if len(hits) <= 60:
                for r in hits:
                    score[r] += 1
        sc = ''.join(norm(span))
        if len(sc) >= 5:  # fused spellings: انافتحنا, مازاغ
            for r, c in self.compact.items():
                if sc in c:
                    score[r] += 3
        ranked = sorted(score.items(), key=lambda kv: -kv[1])
        if not ranked:
            return []
        cut = ranked[min(k, len(ranked)) - 1][1]
        return [r for r, n in ranked if n >= max(cut, 2)][:k + 2]  # keep ties

    def show(self, cid, ref):
        return f"[{cid}] {ayah_text(self.uth, ref)}\n     ترجمه: {self.fool[ref][1]}"


# ---------------- blind citation check ----------------

class Pick(BaseModel):
    candidate: str = Field(description='candidate id, e.g. C3')
    kind: Literal['quotation', 'paraphrase', 'allusion', 'named_mention'] = Field(
        description='quotation: Arabic wording; paraphrase: rendered in Persian; allusion: story/image without wording; '
                    'named_mention: names the verse/surah (e.g. آیت‌الکرسی) without using it')
    confidence: Literal['high', 'medium', 'low']


class CoupletVerdict(BaseModel):
    couplet: int
    picks: List[Pick] = Field(description='every candidate this couplet specifically draws on; empty if none')
    outside_ref: Optional[str] = Field(description='surah:ayah if the couplet clearly draws on a specific ayah that is NOT among the candidates, else null')
    reason: str = Field(description='one short English sentence naming the decisive words')


class BlindPoem(BaseModel):
    couplets: List[CoupletVerdict]


BLIND_SYSTEM = """You are an exacting scholar of the Quran and of Rumi's Divan-e Shams, auditing claimed \
Quranic citations. For each couplet you get a set of candidate ayahs in random order. Some, all or none may \
be cited. Select a candidate only when the couplet points to THAT specific ayah: its distinctive wording, its \
unmistakable story moment or image. A generic religious idea shared by many ayahs is not a citation; if the \
couplet's echo fits several candidates equally, select all of them at low confidence rather than guessing one. \
Selecting nothing is a normal, correct answer. Judge only from the texts given."""


def blind_prompt(corp, poem_lines, items, seed):
    """items: list of (couplet_index, hemistichs, span, candidate_refs). Returns prompt and id->ref maps."""
    rng = random.Random(seed)
    parts, maps = [], {}
    for c, hem, span, refs in items:
        refs = list(dict.fromkeys(refs))
        rng.shuffle(refs)
        ids = {f'C{i + 1}': r for i, r in enumerate(refs)}
        maps[c] = ids
        parts.append(f"### Couplet [{c}]: {' / '.join(hem)}\nCandidates:\n" + '\n'.join(corp.show(i, r) for i, r in ids.items()))
    head = 'Poem for context:\n' + poem_lines + '\n\n' if poem_lines else ''
    return head + '\n\n'.join(parts) + '\n\nReturn one verdict per couplet.', maps


def poem_text(con, pid, cited):
    with LOCK:
        couplets, ok = poem_context(con, pid, cited)
    if not ok:
        return ''
    return '\n'.join(f'[{i}] ' + ' / '.join(c) for i, c in enumerate(couplets))


def stage_blind(client, corp, limit, workers):
    rows = list(csv.DictReader((SHAMS / 'shams-citations.csv').open(encoding='utf-8', newline='')))
    path = OUT / 'blind.jsonl'
    done = done_ids(path)
    by_poem = defaultdict(lambda: defaultdict(list))
    for r in rows:
        by_poem[r['poem_id']][int(r['couplet_index'])].append(r)
    todo = [p for p in by_poem if p not in done][:limit]
    con = sqlite3.connect(f'file:{DB}?mode=ro', uri=True, check_same_thread=False)

    def run(pid):
        items, cited = [], []
        for c, rs in sorted(by_poem[pid].items()):
            hem = json.loads(rs[0]['hemistichs'])
            cited.append((c, tuple(hem)))
            refs = [r['reference'] for r in rs]
            cands = refs + [n for r in refs for n in corp.neighbours(r)] + corp.lexical(hem, rs[0]['verified_span'])
            items.append((c, hem, rs[0]['verified_span'], cands[:10]))
        prompt, maps = blind_prompt(corp, poem_text(con, pid, sorted(cited)), items, seed=pid)
        out, model = call(client, BLIND_SYSTEM, prompt, BlindPoem, 'high')
        got = {v.couplet: v for v in out.couplets}
        recs = []
        for c, rs in sorted(by_poem[pid].items()):
            v, ids = got.get(c), maps[c]
            picks = [dict(ref=ids.get(p.candidate), kind=p.kind, confidence=p.confidence) for p in (v.picks if v else []) if p.candidate in ids]
            recs.append(dict(couplet=c, cited=[r['reference'] for r in rs], candidates=list(ids.values()), picks=picks,
                             outside_ref=v.outside_ref if v else None, reason=v.reason if v else 'MISSING'))
        append(path, {'id': pid, 'model': model, 'couplets': recs})

    run_pool(run, todo, workers, 'blind')


def stage_calib(client, corp, limit, workers):
    path = OUT / 'calib.jsonl'
    done = done_ids(path)
    rng = random.Random(7)
    rej = [r for r in csv.DictReader((SHAMS / 'reviewed.csv').open(encoding='utf-8', newline=''))
           if r['verification_status'] == 'none' and r['shortlist']]
    cases = [dict(id=f"rej:{r['poem_id']}:{r['couplet_index']}", type='rejected', hem=json.loads(r['hemistichs']),
                  cands=json.loads(r['shortlist'])[:8], truth=[]) for r in rng.sample(rej, 30)]
    pos = list(csv.DictReader((SHAMS / 'shams-citations.csv').open(encoding='utf-8', newline='')))
    for r in rng.sample(pos, 20):  # true ayah removed: only neighbours + lexical decoys remain
        hem = json.loads(r['hemistichs'])
        decoys = [x for x in corp.neighbours(r['reference']) + corp.lexical(hem, r['verified_span']) if x != r['reference']]
        cases.append(dict(id=f"held:{r['poem_id']}:{r['couplet_index']}:{r['reference']}", type='true_removed', hem=hem,
                          cands=list(dict.fromkeys(decoys))[:8], truth=[], removed=r['reference']))
    todo = [c for c in cases if c['id'] not in done and c['cands']][:limit]

    def run(case):
        prompt, maps = blind_prompt(corp, '', [(0, case['hem'], '', case['cands'])], seed=case['id'])
        out, model = call(client, BLIND_SYSTEM, prompt, BlindPoem, 'high')
        v = out.couplets[0] if out.couplets else None
        ids = maps[0]
        append(path, {**case, 'model': model, 'picks': [dict(ref=ids.get(p.candidate), kind=p.kind, confidence=p.confidence)
                                                        for p in (v.picks if v else []) if p.candidate in ids],
                      'outside_ref': v.outside_ref if v else None, 'reason': v.reason if v else 'MISSING'})

    run_pool(run, todo, workers, 'calib')


# ---------------- written-text fact check ----------------

class Issue(BaseModel):
    couplet: int
    ref: str
    field: Literal['gloss_fa', 'gloss_en', 'relation', 'strength', 'poem_theme']
    severity: Literal['major', 'minor']
    problem: str = Field(description='what is factually wrong, in one English sentence')
    fix: str = Field(description='the corrected value (for gloss fields: the full corrected sentence in the same language)')


class WrittenReview(BaseModel):
    issues: List[Issue] = Field(description='empty if everything is accurate')


WRITTEN_SYSTEM = """You fact-check AI-written annotations of Quranic citations in Rumi's Divan-e Shams. \
Report only real errors: a gloss that misstates what the ayah says, attributes it to the wrong prophet, \
speaker, addressee or episode, misreads the couplet, or contradicts itself; an English gloss that does not \
match the Persian one; Persian that is ungrammatical or unidiomatic; a relation label that breaks these \
definitions (quotation = Arabic wording of the ayah appears; paraphrase = the ayah is rendered in Persian; \
allusion = the story/image without its wording, including naming a verse or surah such as آیت‌الکرسی); a \
strength that is plainly wrong. Interpretive choices that a reasonable reader of Rumi could make are NOT \
errors. Do not report style preferences. An empty list is the expected answer for accurate annotations."""


def stage_written(client, corp, limit, workers):
    rows = list(csv.DictReader((SHAMS / 'shams-citations.csv').open(encoding='utf-8', newline='')))
    notes = {json.loads(l)['id'][2:]: json.loads(l) for l in (ENRICH / 'links.jsonl').read_text(encoding='utf-8').splitlines()}
    by_poem = defaultdict(list)
    for r in rows:
        by_poem[r['poem_id']].append(r)
    path = OUT / 'written.jsonl'
    done = done_ids(path)
    todo = [p for p in by_poem if p not in done][:limit]
    con = sqlite3.connect(f'file:{DB}?mode=ro', uri=True, check_same_thread=False)

    def run(pid):
        n = notes[pid]
        cited = sorted({(int(r['couplet_index']), tuple(json.loads(r['hemistichs']))) for r in by_poem[pid]})
        poem = poem_text(con, pid, cited) or '\n'.join(f'[{c}] ' + ' / '.join(h) for c, h in cited)
        parts = []
        for l in n['links']:
            ref = l['ref']
            parts.append(f"- couplet [{l['couplet']}] ↔ {ref} ({corp.uth[ref][0]}): {ayah_text(corp.uth, ref)}\n"
                         f"  Fooladvand: {corp.fool[ref][1]}\n  relation: {l['relation']} · strength: {l['strength']}\n"
                         f"  gloss_fa: {l['gloss_fa']}\n  gloss_en: {l['gloss_en']}")
        user = (f"Poem:\n{poem}\n\nPoem theme (AI): {n['theme_en']} | {n['theme_fa']}\n\nAnnotations to check:\n"
                + '\n'.join(parts))
        out, model = call(client, WRITTEN_SYSTEM, user, WrittenReview, 'high')
        append(path, {'id': pid, 'model': model, 'issues': [i.model_dump() for i in out.issues]})

    run_pool(run, todo, workers, 'written')


# ---------------- verse notes ----------------

class VerseIssue(BaseModel):
    ref: str
    field: Literal['topic_en', 'topic_fa', 'figure', 'themes']
    severity: Literal['major', 'minor']
    problem: str
    fix: str = Field(description='corrected value; for figure/themes use keys from the vocabulary')


class VerseReview(BaseModel):
    issues: List[VerseIssue]


class LabelIssue(BaseModel):
    key: str
    problem: str
    fix: str


class LabelReview(BaseModel):
    issues: List[LabelIssue]


VERSE_SYSTEM = """You fact-check AI-written notes on Quran verses. Rules: `figure` names the person, \
group or episode that THIS ayah itself narrates, addresses or names (not one implied by later tradition; \
'none' if no such figure); `topic` must state what the ayah says without error; `themes` must be defensible \
from the ayah. Report only real errors; an empty list is the expected answer when the notes are accurate."""


def stage_verses(client, corp, limit, workers):
    tax = json.loads((ENRICH / 'taxonomy.json').read_text())
    notes = [json.loads(l) for l in (ENRICH / 'verses.jsonl').read_text(encoding='utf-8').splitlines()]
    path = OUT / 'verses.jsonl'
    done = done_ids(path)
    chunks = [notes[i:i + 20] for i in range(0, len(notes), 20)]
    todo = [c for c in chunks if c[0]['id'] not in done][:limit]
    vocab = json.dumps(tax, ensure_ascii=False)
    system = VERSE_SYSTEM + '\n\nVocabulary:\n' + vocab

    def run(chunk):
        body = '\n'.join(f"{v['id']} ({corp.uth[v['id']][0]}): {ayah_text(corp.uth, v['id'])}\n  Fooladvand: {corp.fool[v['id']][1]}\n"
                         f"  themes={v['themes']} figure={v['figure']} topic_en={v['topic_en']!r} topic_fa={v['topic_fa']!r}" for v in chunk)
        out, model = call(client, system, 'Check these notes:\n' + body, VerseReview, 'high')
        append(path, {'id': chunk[0]['id'], 'model': model, 'refs': [v['id'] for v in chunk], 'issues': [i.model_dump() for i in out.issues]})

    run_pool(run, todo, workers, 'verses')
    lpath = OUT / 'labels.json'
    if not lpath.exists():
        out, model = call(client, 'You review Persian UI labels for a scholarly Quran–Rumi visualization. Report wrong, '
                          'misleading or unidiomatic Persian only.', 'Labels (key, English, Persian):\n' + vocab, LabelReview, 'high')
        lpath.write_text(json.dumps({'model': model, 'issues': [i.model_dump() for i in out.issues]}, ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('stage', choices=['blind', 'calib', 'written', 'verses'])
    ap.add_argument('--limit', type=int, default=10**9)
    ap.add_argument('--workers', type=int, default=8)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    client = anthropic.Anthropic(api_key=api_key(), max_retries=4)
    corp = Corpus()
    {'blind': stage_blind, 'calib': stage_calib, 'written': stage_written, 'verses': stage_verses}[a.stage](client, corp, a.limit, a.workers)
    print(json.dumps(dict(USAGE)), f'≈ ${cost():.2f}')


if __name__ == '__main__':
    main()
