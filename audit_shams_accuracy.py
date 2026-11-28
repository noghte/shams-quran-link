"""Deterministic accuracy audit of the Shams–Quran citations and their Opus annotations.

Checks, per link:
  quran_text      Arabic equals the cached Uthmani edition for the reference
  translation     Persian equals the cached Fooladvand edition; surah name and ayah number agree
  meaning_suffix  the appended Ganjoor meaning carries exactly that surah, ayah, Arabic and translation
  span            the verified span occurs in the couplet
  snapshot        the couplet matches the local Ganjoor snapshot (edition drift)
  overlap         how many span words occur in the cited ayah, and whether another ayah matches better
  enrichment      every link and verse has its annotation
Writes enrichment/review/deterministic.json and prints a summary.
"""
import csv
import difflib
import json
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SHAMS = ROOT / 'pilot-output/citations/shams'
QURAN = ROOT / 'pilot-output/quran'
OUT = SHAMS / 'enrichment/review'
DB = ROOT.parent / 'ganjoor_all.s3db'
MAP = str.maketrans({'ي': 'ی', 'ى': 'ی', 'ك': 'ک', 'أ': 'ا', 'إ': 'ا', 'آ': 'ا', 'ٱ': 'ا', 'ؤ': 'و', 'ئ': 'ی', 'ة': 'ه', 'ـ': None})
DIGITS = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')


def norm(text):
    text = unicodedata.normalize('NFC', text or '').translate(MAP)
    text = ''.join(c for c in text if unicodedata.category(c) not in ('Mn', 'Cf'))
    return re.findall(r'[^\W\d_]+', text)


def edition(name):
    body = json.loads((QURAN / f'{name}.json').read_text(encoding='utf-8'))
    assert body['code'] == 200 and body['data']['edition']['identifier'] == name
    out = {}
    for s in body['data']['surahs']:
        for a in s['ayahs']:
            out[f"{s['number']}:{a['numberInSurah']}"] = (s['name'].removeprefix('سُورَةُ '), a['text'])
    return out


def strip_article(w):
    # drop one conjunction/preposition clitic, then the article: وجفان→جفان, کالجواب→جواب, بالحق→حق
    if len(w) > 4 and w[0] in 'وفبلکك' and not w.startswith('ال'):
        w = w[1:]
    for art in ('لل', 'ال'):
        if w.startswith(art) and len(w) > len(art) + 2:
            return w[len(art):]
    return w


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rows = list(csv.DictReader((SHAMS / 'shams-citations.csv').open(encoding='utf-8', newline='')))
    uth, fool, clean = edition('quran-uthmani'), edition('fa.fooladvand'), edition('quran-simple-clean')
    # word index over the whole Quran for "is there a better ayah?"
    words = {ref: {strip_article(w) for w in norm(t)} for ref, (_, t) in clean.items()}
    index = defaultdict(set)
    for ref, ws in words.items():
        for w in ws:
            index[w].add(ref)
    links = {}
    for o in map(json.loads, (SHAMS / 'enrichment/links.jsonl').read_text(encoding='utf-8').splitlines()):
        for l in o['links']:
            links[(o['id'][2:], l['couplet'], l['ref'])] = l
    vnotes = {o['id'] for o in map(json.loads, (SHAMS / 'enrichment/verses.jsonl').read_text(encoding='utf-8').splitlines())}
    con = sqlite3.connect(f'file:{DB}?mode=ro', uri=True) if DB.exists() else None

    results, flags = [], Counter()
    for r in rows:
        ref, pid, c = r['reference'], r['poem_id'], int(r['couplet_index'])
        hem = json.loads(r['hemistichs'])
        f = {}
        name, ar = uth[ref]
        if ref.endswith(':1') and ref != '1:1' and [w for t in ar.split()[:4] for w in norm(t)] == ['بسم', 'الله', 'الرحمن', 'الرحیم']:
            ar = ' '.join(ar.split()[4:])  # the edition prefixes the Basmala, which is not part of the ayah
        f['quran_text'] = r['arabic'] == ar
        f['translation'] = r['fooladvand'] == fool[ref][1]
        f['surah_name'] = r['surah_name'] == name and r['ayah_number'] == ref.split(':')[1]
        suffix = (f"\n\nسورهٔ {r['surah_name']}، آیهٔ {r['ayah_number'].translate(DIGITS)}\n"
                  f"«{r['arabic']}»\nترجمهٔ فولادوند: «{r['fooladvand']}»")
        f['meaning_suffix'] = r['meaning'] == r['original_meaning'] + suffix
        f['span'] = any(r['verified_span'] in h for h in hem)
        # overlap between couplet words and ayah words (Arabic-script, article-insensitive)
        span_w = [strip_article(w) for w in norm(r['verified_span']) if len(w) > 2]
        couplet_w = {strip_article(w) for h in hem for w in norm(h) if len(w) > 2}
        hit = [w for w in span_w if w in words[ref]]
        overlap = len(hit) / len(span_w) if span_w else 0.0
        cands = Counter()
        for w in couplet_w:
            if len(index.get(w, ())) <= 60:  # skip very common words
                for x in index.get(w, ()):
                    cands[x] += 1
        mine = cands.get(ref, 0)
        better = [(x, n) for x, n in cands.most_common(5) if n > mine and n >= 3 and x != ref]
        snap = None
        if con:
            lines = [t for (t,) in con.execute('select text from verse where poem_id=? order by vorder', (int(pid),))]
            joined = ' '.join(hem)
            best = max((difflib.SequenceMatcher(None, ''.join(norm(' '.join(lines[i:i + 2]))), ''.join(norm(joined))).ratio()
                        for i in range(len(lines) - 1)), default=0)
            snap = round(best, 3)
        note = links.get((pid, c, ref))
        res = dict(key=f'{pid}:{c}:{ref}', poem_id=pid, couplet=c, ref=ref, url=r['url'], **f,
                   span_overlap=round(overlap, 2), span_hits=hit, couplet_ayah_shared=mine, better_lexical=better,
                   snapshot_similarity=snap, enriched=note is not None, verse_enriched=ref in vnotes,
                   relation=(note or {}).get('relation'), strength=(note or {}).get('strength'))
        for k in ('quran_text', 'translation', 'surah_name', 'meaning_suffix', 'span', 'enriched', 'verse_enriched'):
            if not res[k]:
                flags[k] += 1
        if res['relation'] == 'quotation' and overlap == 0:
            flags['quotation_without_shared_words'] += 1
        if better:
            flags['another_ayah_shares_more_words'] += 1
        if snap is not None and snap < 0.85:
            flags['snapshot_drift'] += 1
        results.append(res)
    (OUT / 'deterministic.json').write_text(json.dumps(results, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(f'{len(results)} links audited')
    for k in ('quran_text', 'translation', 'surah_name', 'meaning_suffix', 'span', 'enriched', 'verse_enriched',
              'quotation_without_shared_words', 'another_ayah_shares_more_words', 'snapshot_drift'):
        print(f'  {k:34s} {flags[k]} flagged')
    print('relation × overlap==0:', Counter(r['relation'] for r in results if r['span_overlap'] == 0))


if __name__ == '__main__':
    main()
