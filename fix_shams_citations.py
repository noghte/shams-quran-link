"""One-off corrections from the 2026-11-27 accuracy review (enrichment/review/REVIEW.md).

1. Basmala: quoted Arabic for ayah 1 of surahs 2-114 carried the Basmala that alquran.cloud's Uthmani
   edition prefixes; quran_retrieval.strip_basmala now removes it at load time. This rewrites the stored
   Arabic (and the appended meaning that quotes it) in the pipeline CSVs to match.
2. 4572:4 (ghazal 1948): «لا یُلَقّیها … إِلا الصّابِرون» is verbatim 28:80, not 41:35.

Idempotent. Afterwards run prepare_shams_pr.py (clean upstream) and verify_shams_pr.py.
"""
import csv
from pathlib import Path

from enrich_shams import DIGITS, ayah, load_edition
from quran_retrieval import AR, FA, strip_basmala

ROOT = Path(__file__).resolve().parent
CIT = ROOT / 'pilot-output/citations'
FILES = [CIT / 'citations.csv', CIT / 'shams/enriched.csv', CIT / 'shams/reviewed.csv']
REREF = {('4572', '4'): ('41:35', '28:80', 'Accuracy review 2026-11-27: the couplet quotes «وَلَا يُلَقَّىٰهَآ إِلَّا ٱلصَّٰبِرُونَ» '
                                            'verbatim from 28:80; 41:35 reads «إِلَّا ٱلَّذِينَ صَبَرُوا۟». Reference corrected.')}


def suffix(r):
    return (f"\n\nسورهٔ {r['surah_name']}، آیهٔ {str(r['ayah_number']).translate(DIGITS)}\n"
            f"«{r['arabic']}»\nترجمهٔ فولادوند: «{r['fooladvand']}»")


def main():
    ar, fa = load_edition(AR), load_edition(FA)
    for path in FILES:
        if not path.exists():
            continue
        with path.open(encoding='utf-8', newline='') as f:
            reader = csv.DictReader(f)
            fields, rows = reader.fieldnames, list(reader)
        basmala = reref = 0
        for r in rows:
            k = (r['poem_id'], r['couplet_index'])
            if k in REREF and r.get('reference') == REREF[k][0]:
                old, new, note = REREF[k]
                s, n = map(int, new.split(':'))
                name, text = ayah(ar, s, n)
                r.update(reference=new, arabic=text, fooladvand=ayah(fa, s, n)[1],
                         source_url=r['source_url'].replace(old, new) if r.get('source_url') else r.get('source_url', ''))
                if 'surah_name' in r:
                    r.update(surah_name=name, ayah_number=str(n))
                if 'review_note' in r:
                    r['review_note'] = note
                reref += 1
            elif r.get('reference', '').endswith(':1') and r.get('arabic'):
                fixed = strip_basmala(r['reference'], r['arabic'])
                if fixed != r['arabic']:
                    r['arabic'] = fixed
                    basmala += 1
                else:
                    continue
            else:
                continue
            # keep the appended meaning in step with the corrected quotation
            if r.get('meaning') and r.get('original_meaning') and r.get('surah_name') and r['meaning'] != r['original_meaning']:
                r['meaning'] = r['original_meaning'] + suffix(r)
        tmp = path.with_suffix('.csv.tmp')
        with tmp.open('w', encoding='utf-8', newline='') as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)
        tmp.replace(path)
        print(f'{path.relative_to(ROOT)}: {basmala} Basmala quotations fixed, {reref} reference corrected')


if __name__ == '__main__':
    main()
