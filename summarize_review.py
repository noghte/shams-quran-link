"""Triage the Opus review outputs into per-link verdicts and a flagged CSV for human checking."""
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SHAMS = ROOT / 'pilot-output/citations/shams'
R = SHAMS / 'enrichment/review'
RANK = {'high': 3, 'medium': 2, 'low': 1}


def jl(name):
    p = R / name
    return [json.loads(l) for l in p.read_text(encoding='utf-8').splitlines()] if p.exists() else []


def verdict(ref, picks, outside):
    mine = max((RANK[p['confidence']] for p in picks if p['ref'] == ref), default=0)
    others = [p for p in picks if p['ref'] != ref and RANK[p['confidence']] >= max(mine, 2)]
    if mine >= 2 and not others:
        return 'confirmed'
    if mine >= 2:
        return 'confirmed_not_unique'
    if mine == 1:
        return 'weak'
    if others or outside:
        return 'better_ref_elsewhere'
    return 'unsupported'


def main():
    rows = list(csv.DictReader((SHAMS / 'shams-citations.csv').open(encoding='utf-8', newline='')))
    notes = {}
    for o in jl('../links.jsonl'):
        for l in o['links']:
            notes[(o['id'][2:], l['couplet'], l['ref'])] = l
    blind = {}
    for o in jl('blind.jsonl'):
        for c in o['couplets']:
            blind[(o['id'], c['couplet'])] = c
    written = defaultdict(list)
    for o in jl('written.jsonl'):
        for i in o['issues']:
            written[(o['id'], i['couplet'], i['ref'])].append(i)
    verse_issues = defaultdict(list)
    for o in jl('verses.jsonl'):
        for i in o['issues']:
            verse_issues[i['ref']].append(i)
    det = {d['key']: d for d in json.loads((R / 'deterministic.json').read_text(encoding='utf-8'))}

    out, counts = [], Counter()
    for r in rows:
        pid, c, ref = r['poem_id'], int(r['couplet_index']), r['reference']
        b = blind.get((pid, c))
        v = verdict(ref, b['picks'], b['outside_ref']) if b else 'not_reviewed'
        kind = next((p['kind'] for p in (b or {}).get('picks', []) if p['ref'] == ref), '')
        n = notes.get((pid, c, ref), {})
        rel = n.get('relation', '')
        rel_conflict = bool(kind) and not (kind == rel or (kind == 'named_mention' and rel == 'allusion'))
        wi = written.get((pid, c, ref), [])
        counts[v] += 1
        counts['written_major'] += any(i['severity'] == 'major' for i in wi)
        counts['written_minor_only'] += bool(wi) and not any(i['severity'] == 'major' for i in wi)
        counts['relation_disagrees'] += rel_conflict
        basmala = ref.endswith(':1') and ref != '1:1' and r['arabic'].split()[1:2] == ['ٱللَّهِ'] and 'سْمِ' in r['arabic'].split()[0]
        counts['basmala_prefixed_arabic'] += basmala
        out.append(dict(poem_id=pid, couplet=c, ref=ref, url=r['url'], couplet_text=' / '.join(json.loads(r['hemistichs'])),
                        span=r['verified_span'], verdict=v, reviewer_kind=kind, enrichment_relation=rel,
                        relation_disagrees=rel_conflict, other_picks=json.dumps([p for p in (b or {}).get('picks', []) if p['ref'] != ref], ensure_ascii=False),
                        outside_ref=(b or {}).get('outside_ref') or '', reviewer_reason=(b or {}).get('reason', ''),
                        written_issues=json.dumps(wi, ensure_ascii=False), basmala_prefixed_arabic=basmala,
                        lexical_overlap=det[f'{pid}:{c}:{ref}']['span_overlap']))
    flagged = [o for o in out if o['verdict'] not in ('confirmed',) or o['written_issues'] != '[]' or o['relation_disagrees']]
    with (R / 'flagged.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=out[0].keys())
        w.writeheader()
        w.writerows(flagged)
    (R / 'verdicts.json').write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    vi = [i for v in verse_issues.values() for i in v]
    summary = dict(links=len(out), **counts, verse_issues=len(vi), verse_major=sum(i['severity'] == 'major' for i in vi),
                   verse_issue_fields=dict(Counter(i['field'] for i in vi)),
                   models=dict(Counter(o['model'] for o in jl('blind.jsonl') + jl('written.jsonl') + jl('verses.jsonl'))),
                   flagged_rows=len(flagged))
    (R / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
