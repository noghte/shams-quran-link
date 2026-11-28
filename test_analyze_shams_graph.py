import unittest

from analyze_shams_graph import analyze, build_graph


class GraphTests(unittest.TestCase):
    def test_repeated_couplets_are_weights_not_extra_edges(self):
        base = dict(reference='50:30', poem_id='3626', couplet_index='7',
                    surah_name='ق', arabic='arabic', fooladvand='translation',
                    url='https://ganjoor.net/moulavi/shams/ghazalsh/sh1002',
                    hemistichs='["first", "second"]', verified_span='second')
        rows = [base, dict(base, couplet_index='8'),
                dict(base, poem_id='1', reference='1:5'),
                dict(base, poem_id='1')]
        graph, _, records = build_graph(rows)
        stats = analyze(graph)
        self.assertEqual((stats['nodes'], stats['edges'], stats['couplet_links']), (4, 3, 4))
        self.assertEqual(graph['q:50:30']['p:3626']['weight'], 2)
        self.assertEqual((stats['components'], stats['bridges'], stats['cycle_rank']), (1, 3, 0))
        self.assertEqual(len(records), 4)
        with self.assertRaises(AssertionError):
            build_graph([base, base])


if __name__ == '__main__':
    unittest.main()
