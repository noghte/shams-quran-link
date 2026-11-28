"""Apply the agreed rulings of the second reading (enrichment/review/recheck.jsonl) to reviewed.csv.

Only rulings on which Claude Opus 5.5 and Claude Sonnet 5.5 gave the same verdict and the same ayah are applied:
  keep          nothing to change
  drop          the row becomes verification_status "none": no reference, no quotation, meaning back to the
                original; the old reference and the reason go in review_note
  keep_and_add  the couplet takes up a second ayah as well: it goes in the new column extra_references, and the
                appended meaning quotes every ayah, in Quran order
The six disputed links are left as they are, for a human.

Idempotent. Afterwards run prepare_shams_pr.py (clean upstream) and verify_shams_pr.py.
"""
import csv
import json
from pathlib import Path

from enrich_shams import DIGITS, ayah, load_edition
from quran_retrieval import AR, FA

ROOT = Path(__file__).resolve().parent
SHAMS = ROOT / 'pilot-output/citations/shams'
RECHECK = SHAMS / 'enrichment/review/recheck.jsonl'
DATE = '2026-11-28'


def agreed():
    by = {}
    for line in RECHECK.read_text(encoding='utf-8').splitlines():
        r = json.loads(line)
        by.setdefault(r['link'], {})[r['model']] = r
    out = {}
    for link, m in by.items():
        o, s = m['claude-opus-5-5'], m['claude-sonnet-5-5']
        if o['verdict'] == s['verdict'] and (o['ref'] or '') == (s['ref'] or '') and o['verdict'] != 'keep':
            p, c, ref = link.split(':', 2)
            out[f'{p}:{c}'] = (ref, o)               # one ruling per couplet
    assert len(out) == sum(1 for _ in out)
    return out


def refs_of(r):
    """The row's ayahs in Quran order: the reference, then any extra ones."""
    refs = [r['reference']] + [x for x in r.get('extra_references', '').split(';') if x]
    return sorted(dict.fromkeys(refs), key=lambda x: tuple(map(int, x.split(':'))))


def block(ar, fa, ref):
    s, n = map(int, ref.split(':'))
    name, text = ayah(ar, s, n)
    return (f"\n\nسورهٔ {name}، آیهٔ {str(n).translate(DIGITS)}\n"
            f"«{text}»\nترجمهٔ فولادوند: «{ayah(fa, s, n)[1]}»")


def main():
    ar, fa = load_edition(AR), load_edition(FA)
    rulings = agreed()
    path = SHAMS / 'reviewed.csv'
    with path.open(encoding='utf-8', newline='') as f:
        reader = csv.DictReader(f)
        fields, rows = list(reader.fieldnames), list(reader)
    if 'extra_references' not in fields:
        fields.insert(fields.index('reference') + 1, 'extra_references')
        for r in rows:
            r['extra_references'] = ''
    done = {'drop': 0, 'keep_and_add': 0}
    for r in rows:
        k = f"{r['poem_id']}:{r['couplet_index']}"
        if k not in rulings:
            continue
        cited, o = rulings[k]
        note = f"Second reading {DATE} (Claude Opus 5.5 and Claude Sonnet 5.5 agree): "
        if o['verdict'] == 'drop':
            if r['verification_status'] == 'none':
                continue                                   # already applied
            assert r['verification_status'] == 'supported' and r['reference'] == cited, k
            r.update(verification_status='none', verification_reason=o['reason_fa'], reference='', extra_references='',
                     arabic='', fooladvand='', surah_name='', ayah_number='', source_url='', verified_span='',
                     meaning=r['original_meaning'],
                     review_note=note + f"dropped; was {cited}; " + o['reason_en'])
            done['drop'] += 1
        elif o['verdict'] == 'keep_and_add':
            assert r['verification_status'] == 'supported' and r['reference'] == cited, k
            if o['ref'] in r['extra_references'].split(';'):
                continue
            r['extra_references'] = ';'.join(x for x in [*r['extra_references'].split(';'), o['ref']] if x)
            r['meaning'] = r['original_meaning'] + ''.join(block(ar, fa, x) for x in refs_of(r))
            r['review_note'] = note + f"the couplet also takes up {o['ref']}; " + o['reason_en']
            done['keep_and_add'] += 1
        else:
            raise ValueError(f"no rule for {o['verdict']}")
    tmp = path.with_suffix('.csv.tmp')
    with tmp.open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)
    print(f'{len(rulings)} agreed changes; applied now: {done}')


if __name__ == '__main__':
    main()
