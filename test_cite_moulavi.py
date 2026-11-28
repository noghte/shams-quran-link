import unittest
from unittest.mock import patch

from cite_moulavi import ask, batch_request, question, route
from quran_retrieval import normalized


class CitationTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(poem_id=8, couplet_index=2, poet='moulavi', poet_name='مولوی', full_title='مثنوی',
                        hemistichs=['خَرَّ مُوسیٰ صَعِقا', 'دیگر'], meaning='توضیح')
        self.short = {'refs': ['7:143', '8:36'], 'exact': {}}

    def test_routes_uncertainty_without_assigning_a_reference(self):
        for pick, check in [(('uncertain', .98), None), (('7:143', .65), None),
                            (('7:143', .99), ('insufficient', .98)), (('7:143', .99), ('line0', .7))]:
            with self.subTest(pick=pick, check=check):
                self.assertEqual(route(self.row, self.short, pick, check)[0], 'batch_review')

    def test_quote_requires_agreement_on_the_hemistich(self):
        pick, check = ('7:143', .98), ('line0', .99)
        self.assertEqual(route(self.row, self.short, pick, check)[0], 'jev_proposal')
        self.short['exact'] = {'7:143': [[4, 'test', self.row['hemistichs'][1]]]}
        self.assertEqual(route(self.row, self.short, pick, check)[0], 'jev_proposal')
        self.short['exact']['8:36'] = [[3, 'other', 'دیگر']]
        self.assertEqual(route(self.row, self.short, pick, check)[0], 'batch_review')
        del self.short['exact']['8:36']
        self.assertEqual(route(self.row, self.short, pick, ('line1', .99))[0], 'quotation_match')

    def test_independent_batch_and_missing_jev_answer(self):
        req = batch_request(self.row)
        self.assertEqual(req['custom_id'], '8:2')
        self.assertNotIn('7:143', str(req))
        self.assertTrue(req['body']['response_format']['json_schema']['strict'])
        q = question(self.row, ['7:143'], {'7:143': ('عربی','فارسی','متن')})
        with patch('cite_moulavi.decisions', return_value={'answers': {}}):
            with self.assertRaisesRegex(ValueError, 'Missing'):
                ask([('8:2', 'hash', q)])
        self.assertEqual(normalized('مُوسَىٰ'), normalized('موسی'))
