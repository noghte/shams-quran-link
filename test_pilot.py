"""Offline regression checks for the pilot's paid stages and patch export."""
import unittest
from copy import deepcopy
from unittest.mock import Mock, patch

import requests
import pyarrow as pa

import pilot


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(poem_id=7893, couplet_index=25, poet='moulavi', poet_name='مولوی',
                        full_title='مثنوی', hemistichs=['طور مست', 'موسی'], meaning=None,
                        human_meaning='خوانش انسانی')
        self.entry = dict(key='7893:25', status='pending', row=self.row)
        self.state = dict(entries=[self.entry], sources={})
        self.match = dict(decision='candidate', span='طور مست', surah=7, ayah=143, alternatives=[])
        self.data = [dict(edition=dict(identifier=edition, name=name), text=text,
                          surah=dict(number=7, name='الأعراف'), numberInSurah=143)
                     for edition, name, text in [(pilot.FA, 'فولادوند', 'ترجمه'), (pilot.AR, 'عربی', 'عَرَبِيّ')]]
        self.reading = dict(decision='supported', prose='خوانش پیشنهادی', reason='پیوند مشخص')

    def process(self):
        self.entry['status'] = pilot.process(self.state, self.entry, Mock(), Mock(), 'prompt', Mock())

    def test_selection_keeps_exact_pinned_verses_and_original_fields(self):
        originals = [dict(self.row, poem_id=p, couplet_index=i) for p, i in pilot.KEYS]
        others = [dict(self.row, poet='hafez'), dict(self.row, kind='prose')]
        table = pa.Table.from_pylist([{'kind': 'verse', **r} for r in others + originals])
        with patch('pilot.HfFileSystem'), patch('pilot.pq.ParquetFile') as parquet:
            parquet.return_value.read_row_group.return_value = table
            rows = pilot.sample()
        self.assertEqual(rows, [dict(r, kind='verse') for r in originals])

    def test_screen_can_abstain_without_openai(self):
        with patch('pilot.screen', return_value={'probability': 0.01}), patch('pilot.infer') as infer:
            self.process()
            infer.assert_not_called()
        self.assertEqual(self.entry['status'], 'screened_out')

    def test_valid_but_unrelated_verse(self):
        self.entry['screen'] = {'probability': 0.9}
        with patch('pilot.get_data', return_value=self.data), patch('pilot.infer', side_effect=[
                self.match, dict(decision='ambiguous', reason='پیوند کافی نیست', prose='')]):
            self.process()
        self.assertEqual(self.entry['status'], 'ambiguous')
        self.assertNotIn('proposed', self.entry)

    def test_wrong_edition_then_transient_failure_then_resume(self):
        wrong = deepcopy(self.data)
        wrong[0]['edition']['identifier'] = 'fa.ayati'
        with patch('pilot.get_data', side_effect=[wrong, requests.Timeout(), self.data]), \
             patch('pilot.screen', return_value={'probability': 0.9}) as screen, \
             patch('pilot.infer', side_effect=[self.match, self.reading]) as infer:
            with self.assertRaisesRegex(ValueError, 'edition mismatch'):
                self.process()
            with self.assertRaises(requests.Timeout):
                self.process()
            self.process()
            screen.assert_called_once()
            self.assertEqual(infer.call_count, 2)
        self.assertEqual(pilot.patch(self.state, [self.row]), [])
        self.entry['review'] = 'approve'
        changes = pilot.patch(self.state, [self.row])
        self.assertEqual(changes, pilot.patch(self.state, [self.row]))
        self.assertIn('«عَرَبِيّ»', changes[0]['new_meaning'])
        self.assertIn('«ترجمه»', changes[0]['new_meaning'])
        self.assertIsNone(changes[0]['old_meaning'])
        with self.assertRaisesRegex(ValueError, 'Stale'):
            pilot.patch(self.state, [dict(self.row, meaning='changed')])


if __name__ == '__main__':
    unittest.main()
