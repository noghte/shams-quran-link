"""Embed reviewed citations + Opus 5.5 enrichment into shams-atlas.html.

Inputs: the reviewed shams-citations.csv (authoritative text), the enrichment sidecar
(taxonomy.json, verses.jsonl, links.jsonl), the cached Quran edition (surah lengths and
revelation type) and the local Ganjoor snapshot (size of each Divan section).
Links without enrichment are still shown; their AI fields are simply empty.
"""
import csv
import json
import sqlite3
from collections import Counter
from pathlib import Path

from audit_shams_accuracy import norm

ROOT = Path(__file__).resolve().parent
SHAMS = ROOT / 'pilot-output/citations/shams'
ENRICH = SHAMS / 'enrichment'
PAGE = ROOT / 'shams-atlas.html'
DB = ROOT.parent / 'ganjoor_all.s3db'
MARK = '<script type="application/json" id="sa-data">'

# 18 themes folded into three colour families (three hues is the validated all-pairs cap).
FAMILIES = [
    dict(key='divine', en='The Divine', fa='خدا و آفرینش',
         themes=['tawhid_divine_names', 'divine_sovereignty_decree', 'theophany_divine_light',
                 'creation_signs', 'revelation_guidance']),
    dict(key='soul', en='Soul & Path', fa='جان و سلوک',
         themes=['human_station_covenant', 'nafs_and_heart', 'ascension_nearness', 'beauty_longing_union',
                 'worship_ritual', 'sacrifice_spending', 'patience_trust_gratitude', 'mercy_repentance',
                 'worldliness_heedlessness']),
    dict(key='last', en='Last Things', fa='معاد',
         themes=['death_resurrection_return', 'eschaton_judgment', 'paradise_wine', 'wrath_chastisement']),
]
# Divan sections in reading order; sizes come from the snapshot when available.
SECTIONS = [('ghazalsh', 'Ghazals', 'غزلیات', 3229), ('tarjeeat', 'Tarjiʿat', 'ترجیعات', 44),
            ('robaeesh', 'Robaʿiyat', 'رباعیات', 1995)]


def strip_basmala(ref, text):
    """The cached Uthmani edition prefixes ayah 1 of surahs 2-114 with the Basmala; Fooladvand does not."""
    toks = text.split()
    if ref.endswith(':1') and ref != '1:1' and [w for t in toks[:4] for w in norm(t)] == ['بسم', 'الله', 'الرحمن', 'الرحیم']:
        return ' '.join(toks[4:])
    return text


def review_verdicts():
    path = ENRICH / 'review/verdicts.json'
    if not path.exists():
        return {}
    out = {}
    for v in json.loads(path.read_text(encoding='utf-8')):
        alts = [p['ref'] for p in json.loads(v['other_picks']) if p['confidence'] != 'low'] + ([v['outside_ref']] if v['outside_ref'] else [])
        out[(v['poem_id'], v['couplet'], v['ref'])] = (v['verdict'], list(dict.fromkeys(alts)), v['reviewer_reason'])
    return out


def jsonl(path):
    if not path.exists():
        return {}
    return {o['id']: o for o in map(json.loads, path.read_text(encoding='utf-8').splitlines())}


def section_sizes():
    sizes = {k: n for k, *_, n in SECTIONS}
    if DB.exists():
        con = sqlite3.connect(f'file:{DB}?mode=ro', uri=True)
        for key in sizes:
            nums = [int(u.rsplit('/sh', 1)[1]) for (u,) in con.execute(
                'select url from poem where url like ?', (f'%/moulavi/shams/{key}/sh%',)) if u.rsplit('/sh', 1)[1].isdigit()]
            if nums:
                sizes[key] = max(nums)
    return sizes


def main():
    with (SHAMS / 'shams-citations.csv').open(encoding='utf-8', newline='') as f:
        rows = list(csv.DictReader(f))
    tax = json.loads((ENRICH / 'taxonomy.json').read_text())
    theme_family = {t: fam['key'] for fam in FAMILIES for t in fam['themes']}
    assert set(theme_family) == {t['key'] for t in tax['themes']}, 'every theme needs a family'
    vnotes, pnotes = jsonl(ENRICH / 'verses.jsonl'), jsonl(ENRICH / 'links.jsonl')

    quran = json.loads((ROOT / 'pilot-output/quran/quran-uthmani.json').read_text())['data']['surahs']
    surahs, offset, start = [], 0, {}
    for s in quran:
        start[s['number']] = offset
        surahs.append(dict(n=s['number'], ar=s['name'].removeprefix('سُورَةُ '), en=s['englishName'],
                           len=len(s['ayahs']), rev=s['revelationType'].lower()))
        offset += len(s['ayahs'])

    sizes = section_sizes()
    sections, base = [], 0
    for key, en, fa, _ in SECTIONS:
        sections.append(dict(key=key, en=en, fa=fa, start=base, size=sizes[key]))
        base += sizes[key]
    sec_start = {s['key']: s['start'] for s in sections}

    verses, poems, links = {}, {}, []
    verdicts = review_verdicts()
    for r in rows:
        ref, pid = r['reference'], r['poem_id']
        s, a = map(int, ref.split(':'))
        if ref not in verses:
            n = vnotes.get(ref, {})
            verses[ref] = dict(name=r['surah_name'], ar=strip_basmala(ref, r['arabic']), fa=r['fooladvand'], x=start[s] + a - 1,
                               rev=surahs[s - 1]['rev'], th=n.get('themes', []), fig=n.get('figure', ''),
                               ten=n.get('topic_en', ''), tfa=n.get('topic_fa', ''))
        if pid not in poems:
            sec, num = r['url'].split('/')[-2:]
            num = int(num.removeprefix('sh'))
            n = pnotes.get(f'p:{pid}', {})
            poems[pid] = dict(sec=sec, num=num, x=sec_start[sec] + num - 1, url=r['url'],
                              ten=n.get('theme_en', ''), tfa=n.get('theme_fa', ''))
        note = next((l for l in pnotes.get(f'p:{pid}', {}).get('links', [])
                     if l['couplet'] == int(r['couplet_index']) and l['ref'] == ref), {})
        links.append(dict(q=ref, p=pid, c=int(r['couplet_index']), h=json.loads(r['hemistichs']),
                          span=r['verified_span'], rel=note.get('relation', ''), str=note.get('strength', ''),
                          gfa=note.get('gloss_fa', ''), gen=note.get('gloss_en', '')))
        rv, alt, why = verdicts.get((pid, int(r['couplet_index']), ref), ('', [], ''))
        if rv and rv != 'confirmed':
            links[-1].update(rv=rv, alt=alt, why=why)

    payload = dict(families=[{k: v for k, v in f.items()} for f in FAMILIES], taxonomy=tax,
                   surahs=surahs, sections=sections, verses=verses, poems=poems, links=links,
                   model='claude-opus-5-5')
    missing = [r for r, v in verses.items() if not v['th']]
    assert not missing, f'verses without enrichment themes: {missing[:10]}'
    data = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')
    html = PAGE.read_text(encoding='utf-8')
    before, tail = html.split(MARK, 1)
    _, after = tail.split('</script>', 1)
    html = before + MARK + data + '</script>' + after
    assert len(html.encode()) < 1_048_576, 'atlas exceeds the 1 MB inline limit'
    PAGE.write_text(html, encoding='utf-8')
    print('revelation', dict(Counter(v['rev'] for v in verses.values())))
    enriched = sum(bool(l['rel']) for l in links)
    print(f'{len(links)} links ({enriched} enriched), {len(poems)} poems, {len(verses)} verses; '
          f'{len(html.encode()) / 1024:.0f} KB; relations {dict(Counter(l["rel"] for l in links))}')


if __name__ == '__main__':
    main()
