import unittest

from enrich_shams import enrich


class ShamsEnrichmentTests(unittest.TestCase):
    def test_preserves_meaning_and_requires_both_source_texts(self):
        row = dict(poem_id='1', couplet_index='0', meaning='  شرح\nبیت ', reference='1:1',
                   citation_status='quotation_match', arabic='عَرَبی', fooladvand='فارسی')
        def edition(text, name):
            return {'edition': {'name': name}, 'surahs': [{'name': 'سُورَةُ الفاتحة', 'number': 1,
                    'ayahs': [{'numberInSurah': 1, 'text': text}]}]}
        ar, fa = edition('عَرَبی', ''), edition('فارسی', 'فولادوند')
        result = enrich(row, ar, fa)
        self.assertEqual(result['meaning'], row['meaning'] + '\n\nسورهٔ الفاتحة، آیهٔ ۱\n«عَرَبی»\nترجمهٔ فولادوند: «فارسی»')
        with self.assertRaisesRegex(ValueError, 'Source text mismatch'):
            enrich(dict(row, fooladvand='دیگر'), ar, fa)
        held = enrich(dict(row, poem_id='5752', couplet_index='8', reference='81:16'), ar, fa)
        self.assertEqual((held['meaning'], held['reference'], held['citation_status']),
                         (row['meaning'], '', 'batch_review'))
