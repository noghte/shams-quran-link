import json
import unittest

from prepare_shams_pr import AI, update_poem
from review_shams import resolve_span


class ShamsBatchTests(unittest.TestCase):
    def test_span_recovered_from_original_with_marks(self):
        self.assertEqual(resolve_span("خر موسی", ["پس خَرَّ موسی رفت"]), "خَرَّ موسی")
        self.assertEqual(resolve_span("خر موسی", ["خَرَّ موسی", "خَر موسی"]), "")

    def test_upstream_protects_human_and_preserves_bytes(self):
        poem = {
            "Id": 1,
            "FullUrl": "/moulavi/shams/sample",
            "Verses": [
                {"Text": "الف", "CoupletIndex": 0, "CoupletSummary": AI + "شرح"},
                {"Text": "ب", "CoupletIndex": 1, "CoupletSummary": "انسانی"},
            ],
        }
        raw = json.dumps(poem, ensure_ascii=False, indent=2) + "\n"
        row = dict(
            poem_id="1",
            couplet_index="0",
            url="https://ganjoor.net/moulavi/shams/sample",
            human_meaning="",
            hemistichs='["الف"]',
            original_meaning="شرح",
            meaning="شرح\n\nآیه",
            arabic="نص",
            fooladvand="ترجمه",
        )
        new, skipped = update_poem(
            raw, [row, dict(row, couplet_index="1", hemistichs='["ب"]')]
        )
        self.assertEqual(skipped, {"1:1": "human_or_unmarked_summary"})
        self.assertEqual(
            update_poem(raw, [dict(row, poem_id="2")]),
            (raw, {"2:0": "upstream_poem_changed"}),
        )
        self.assertEqual(new, raw.replace(AI + "شرح", AI + "شرح\\n\\nآیه"))
