# /// script
# requires-python = ">=3.10"
# dependencies = ["openai>=1.100,<3", "numpy", "scikit-learn", "python-dotenv", "requests", "pyarrow", "huggingface-hub", "pydantic>=2"]
# ///
"""Build the local Shams append-only draft and subset the existing Batch queues."""
import csv
import json

from cite_moulavi import DEST, batch_request, write_jsonl
from quran_retrieval import AR, FA, QURAN, key, strip_basmala

PREFIX = 'https://ganjoor.net/moulavi/shams'
# Editorial holds on the previous single-ayah proposals, keyed to the specific attribution.
HOLDS = {
    ('5752:8', '81:16'): 'The couplet pairs the wording of 81:15 and 81:16.',
    ('2863:4', '27:16'): 'Bird speech alone does not distinguish the specific passage about Solomon.',
}
DIGITS = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')


def load_edition(identifier):
    body = json.loads((QURAN / f'{identifier}.json').read_text(encoding='utf-8'))
    data = body['data']
    if body['code'] != 200 or data['edition']['identifier'] != identifier:
        raise ValueError(f'Unexpected edition {identifier}')
    return data


def ayah(edition, surah, number):
    chapter = edition['surahs'][surah - 1]
    verse = chapter['ayahs'][number - 1]
    if surah < 1 or number < 1 or chapter['number'] != surah or verse['numberInSurah'] != number:
        raise ValueError(f'Invalid coordinates {surah}:{number}')
    text = strip_basmala(f'{surah}:{number}', verse['text'])  # no-op unless the Arabic Basmala prefixes ayah 1
    return chapter['name'].removeprefix('سُورَةُ '), text


def enrich(row, arabic, persian):
    ref = row['reference']
    hold = HOLDS.get((key(row), ref), '')
    result = {**row, 'original_meaning': row['meaning'], 'enrichment_status': 'needs_review',
              'surah_name': '', 'ayah_number': '', 'review_note': hold}
    if hold:
        result.update(citation_status='batch_review', route_reason='shams_editorial_hold',
                      reference='', arabic='', fooladvand='', source_url='')
    if result['citation_status'] == 'batch_review':
        return result
    if row['citation_status'] not in ('quotation_match', 'jev_proposal', 'pilot_supported') or not ref:
        raise ValueError(f'Unexpected citation status for {key(row)}')
    surah, number = map(int, ref.split(':'))
    name, text = ayah(arabic, surah, number)
    _, translation = ayah(persian, surah, number)
    if not text or not translation or (text, translation) != (row['arabic'], row['fooladvand']):
        raise ValueError(f'Source text mismatch for {key(row)}')
    translator = persian['edition']['name']
    suffix = (f"سورهٔ {name}، آیهٔ {str(number).translate(DIGITS)}\n"
              f"«{text}»\nترجمهٔ {translator}: «{translation}»")
    result.update(meaning=row['meaning'] + '\n\n' + suffix, surah_name=name, ayah_number=number,
                  enrichment_status='draft_appended')
    return result


def main():
    with (DEST/'citations.csv').open(encoding='utf-8', newline='') as f:
        rows = [r for r in csv.DictReader(f) if r['url'].startswith(PREFIX)]
    keys = {key(r) for r in rows}
    if not rows or len(keys) != len(rows):
        raise ValueError('Empty Shams selection or duplicate source keys')
    ar, fa = load_edition(AR), load_edition(FA)
    enriched = [enrich(r, ar, fa) for r in rows]
    pending = {key(r) for r in enriched if r['enrichment_status'] == 'needs_review'}

    with (DEST/'batch-audit.jsonl').open(encoding='utf-8') as f:
        audit = [obj for obj in map(json.loads, f) if obj['custom_id'] in keys]
    audit_ids = {r['custom_id'] for r in audit}
    follow_up = pending - audit_ids
    review = [batch_request({**r, 'hemistichs': json.loads(r['hemistichs'])}) for r in rows
              if key(r) in follow_up]
    dest = DEST/'shams'
    dest.mkdir(exist_ok=True)
    write_jsonl(dest/'batch-audit.jsonl', audit)
    write_jsonl(dest/'batch-review.jsonl', review)
    tmp = dest/'enriched.csv.tmp'
    with tmp.open('w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=enriched[0].keys())
        writer.writeheader()
        writer.writerows(enriched)
    tmp.replace(dest/'enriched.csv')
    print(f'{len(rows)} candidates, {len(rows)-len(pending)} draft appendices, {len(pending)} pending; '
          f'{len(audit)} audit and {len(review)} follow-up requests.')


if __name__ == '__main__':
    main()
