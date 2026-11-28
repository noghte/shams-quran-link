import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pyarrow as pa
import pyarrow.dataset as ds

from filter_moulavi import DEFAULT_GROUPS, classify, export, keyword_groups, tokens


class KeywordExportTests(unittest.TestCase):
    def test_extracts_whole_words_from_each_target_meaning(self):
        base = dict(poem_id=1, poet='moulavi', kind='verse', hemistichs=['الف، ب', 'ج\nد'],
                    human_meaning='اشاره به قرآن')
        entries = [
            {'meaning': 'اِشـاره‌به قرا\u0653ن.'},
            {'meaning': 'تلمیح قرآني، ارجاع'},
            {'meaning': 'تلمیحی به قرآن'},
            {'meaning': 'اشاره قرآنی'},
            {'meaning': 'اشاره'},
            {'meaning': 'قرآن'},
            {'meaning': None},
            {'meaning': 'اشاره به قرآن', 'kind': 'prose'},
            {'meaning': 'اشاره به قرآن', 'poet': 'hafez'},
        ]
        rows = [{**base, 'couplet_index': i, **entry} for i, entry in enumerate(entries)]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'rows.csv'
            export(ds.dataset(pa.Table.from_pylist(rows)), keyword_groups(DEFAULT_GROUPS), path)
            with path.open(encoding='utf-8', newline='') as stream:
                matches = list(csv.DictReader(stream))
        self.assertEqual([r['couplet_index'] for r in matches], ['0', '1'])
        self.assertEqual(matches[0]['meaning'], entries[0]['meaning'])
        self.assertEqual(json.loads(matches[0]['hemistichs']), base['hemistichs'])
        self.assertEqual(tokens('كتاب،ياد،آب،اب'), ['کتاب', 'یاد', 'آب', 'اب'])

    def test_invalid_keyword_groups(self):
        for groups in ([], [[]], [['ـ']], [['دو کلمه']]):
            with self.subTest(groups=groups), self.assertRaises(ValueError):
                keyword_groups(groups)

    def test_jev_screens_only_misses_and_resumes_for_both_answers(self):
        rows = [dict(poem_id=10, couplet_index=i, poet='moulavi', kind='verse',
                     meaning=text, hemistichs=['بیت']) for i, text in enumerate(
                         ['اشاره به قرآن', 'این بیت', 'بیت دیگری'])]
        data = ds.dataset(pa.Table.from_pylist(rows))
        groups = keyword_groups(DEFAULT_GROUPS)
        with tempfile.TemporaryDirectory() as directory, patch.dict('os.environ', OPENROUTER_API_KEY='test'):
            output = Path(directory) / 'verses.csv'
            db = Path(directory) / 'scores.sqlite3'
            with patch('filter_moulavi.classify', side_effect=ValueError('missing answer')):
                output.write_text('prior export')
                with self.assertRaisesRegex(ValueError, 'missing answer'):
                    export(data, groups, output, db)
                self.assertEqual(output.read_text(), 'prior export')
            with patch('filter_moulavi.classify', return_value=(
                    [('10:2', 'no', 0.1), ('10:1', 'yes', 0.85)], 0.001)) as ask:
                export(data, groups, output, db)
                ask.assert_called_once_with(rows[1:])
                first = output.read_bytes()
                export(data, groups, output, db)
                self.assertEqual(ask.call_count, 1)
                self.assertEqual(first, output.read_bytes())
            with output.open(newline='', encoding='utf-8') as stream:
                hits = list(csv.DictReader(stream))
            self.assertEqual([(r['couplet_index'], r['selection_method'], r['jev_probability']) for r in hits],
                             [('0', 'keyword', ''), ('1', 'jev', '0.85')])

    def test_missing_decision_is_an_error(self):
        with patch('filter_moulavi.decisions', return_value={'answers': {}}):
            with self.assertRaisesRegex(ValueError, 'couplet keys'):
                classify([dict(poem_id=10, couplet_index=2, meaning='', hemistichs=['بیت'])])
