"""Apply the verified Opus review fixes to the AI enrichment sidecar (never to the reviewed CSV).

- gloss_fa / gloss_en / relation fixes from the written-text review
- verse `figure` fixes from the verse review
- Persian taxonomy label fixes
Originals are kept in *.prereview.* backups, and each changed record notes what changed.
Idempotent: rerunning starts from the backups.
"""
import json
import shutil
from pathlib import Path

E = Path(__file__).resolve().parent / 'pilot-output/citations/shams/enrichment'
R = E / 'review'


def backup(name):
    src, bak = E / name, E / name.replace('.', '.prereview.', 1)
    if not bak.exists():
        shutil.copy(src, bak)
    return bak


def main():
    # links
    issues = {}
    for o in map(json.loads, (R / 'written.jsonl').read_text(encoding='utf-8').splitlines()):
        for i in o['issues']:
            issues.setdefault((o['id'], i['couplet'], i['ref']), []).append(i)
    out, changed = [], 0
    for o in map(json.loads, backup('links.jsonl').read_text(encoding='utf-8').splitlines()):
        for l in o['links']:
            for i in issues.get((o['id'][2:], l['couplet'], l['ref']), []):
                if i['field'] in ('gloss_fa', 'gloss_en') or (i['field'] == 'relation' and i['fix'] in ('quotation', 'paraphrase', 'allusion')):
                    l.setdefault('review', []).append({'field': i['field'], 'was': l[i['field']], 'problem': i['problem']})
                    l[i['field']] = i['fix']
                    changed += 1
        out.append(json.dumps(o, ensure_ascii=False))
    (E / 'links.jsonl').write_text('\n'.join(out) + '\n', encoding='utf-8')
    # verses
    vfix = {}
    for o in map(json.loads, (R / 'verses.jsonl').read_text(encoding='utf-8').splitlines()):
        for i in o['issues']:
            vfix.setdefault(i['ref'], []).append(i)
    vout, vchanged = [], 0
    for v in map(json.loads, backup('verses.jsonl').read_text(encoding='utf-8').splitlines()):
        for i in vfix.get(v['id'], []):
            if i['field'] == 'figure':
                v.setdefault('review', []).append({'field': 'figure', 'was': v['figure'], 'problem': i['problem']})
                v['figure'] = i['fix']
                vchanged += 1
        vout.append(json.dumps(v, ensure_ascii=False))
    (E / 'verses.jsonl').write_text('\n'.join(vout) + '\n', encoding='utf-8')
    # Persian labels
    tax = json.loads(backup('taxonomy.json').read_text())
    fa = {'death_resurrection_return': 'مرگ، رستاخیز و معاد', 'none': 'هیچ‌کدام', 'human_station_covenant': 'مقام انسان و میثاق الست',
          'iblis_satan': 'ابلیس / شیطان', 'worldliness_heedlessness': 'دنیادوستی و غفلت'}
    for group in ('themes', 'figures'):
        for t in tax[group]:
            if t['key'] in fa:
                t['fa'] = fa[t['key']]
    (E / 'taxonomy.json').write_text(json.dumps(tax, ensure_ascii=False, indent=2) + '\n')
    print(f'{changed} link fields, {vchanged} verse figures, {len(fa)} Persian labels updated')


if __name__ == '__main__':
    main()
