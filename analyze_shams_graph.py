"""Analyze the reviewed citation snapshot and embed it in the D3 explorer."""
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

import networkx as nx
from networkx.algorithms import bipartite

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'pilot-output/citations/shams/shams-citations.csv'


def build_graph(rows):
    graph = nx.Graph()
    verses = {}
    records = []
    seen = set()
    for row in rows:
        ref, poem = row['reference'], row['poem_id']
        surah, ayah = map(int, ref.split(':'))
        assert 1 <= surah <= 114 and ayah > 0
        assert row['url'].startswith('https://ganjoor.net/moulavi/shams/')
        couplet = int(row['couplet_index'])
        key = poem, couplet, ref
        assert key not in seen and couplet >= 0, key
        seen.add(key)
        verse = dict(name=row['surah_name'], ar=row['arabic'], fa=row['fooladvand'])
        assert ref not in verses or verses[ref] == verse
        verses[ref] = verse
        path = row['url'].split('/')
        category = {'ghazalsh': 'غزل', 'robaeesh': 'رباعی', 'tarjeeat': 'ترجیع'}.get(path[-2], path[-2])
        label = f"{category} {path[-1].removeprefix('sh')}"
        q, p = f'q:{ref}', f'p:{poem}'
        graph.add_node(q, kind='verse', label=ref, surah=surah, bipartite=0)
        graph.add_node(p, kind='poem', label=label, bipartite=1)
        if graph.has_edge(q, p):
            graph[q][p]['weight'] += 1
        else:
            graph.add_edge(q, p, weight=1)
        hemistichs = json.loads(row['hemistichs'])
        assert len(hemistichs) == 2 and all(isinstance(h, str) and h for h in hemistichs)
        records.append(dict(q=q, p=p, c=couplet, h=hemistichs, span=row['verified_span'], url=row['url']))
    assert graph and nx.is_bipartite(graph)
    assert sum(d['weight'] for _, _, d in graph.edges(data=True)) == len(records)
    return graph, verses, records


def analyze(graph):
    components = sorted(nx.connected_components(graph), key=lambda c: (-len(c), min(c)))
    core = nx.core_number(graph)
    between = nx.betweenness_centrality(graph, weight=None)
    for i, component in enumerate(components):
        for node in component:
            graph.nodes[node].update(component=i, degree=graph.degree(node),
                                     strength=graph.degree(node, weight='weight'),
                                     core=core[node], betweenness=between[node])
    q = {n for n, d in graph.nodes(data=True) if d['kind'] == 'verse'}
    p = set(graph) - q
    giant = graph.subgraph(components[0])
    rank = lambda nodes: [dict(id=n, **graph.nodes[n]) for n in sorted(nodes, key=lambda n: (-graph.degree(n), n))[:10]]
    return dict(networkx_version=nx.__version__, nodes=len(graph), verses=len(q), poems=len(p),
                edges=graph.number_of_edges(), couplet_links=sum(d['weight'] for _, _, d in graph.edges(data=True)),
                bipartite_density=bipartite.density(graph, q), components=len(components),
                component_sizes=[len(c) for c in components], largest_component_nodes=len(giant),
                largest_component_edges=giant.number_of_edges(),
                largest_component_diameter=nx.diameter(giant),
                largest_component_mean_distance=nx.average_shortest_path_length(giant),
                leaves=sum(d == 1 for _, d in graph.degree()), bridges=len(list(nx.bridges(graph))),
                cycle_rank=graph.number_of_edges()-len(graph)+len(components),
                max_core=max(core.values()), core_sizes=dict(Counter(core.values())),
                verse_degree_histogram=dict(sorted(Counter(graph.degree(n) for n in q).items())),
                poem_degree_histogram=dict(sorted(Counter(graph.degree(n) for n in p).items())),
                mean_verse_degree=graph.number_of_edges()/len(q), mean_poem_degree=graph.number_of_edges()/len(p),
                bipartite_clustering_jaccard=bipartite.average_clustering(graph, mode='dot'),
                top_verses=rank(q), top_poems=rank(p),
                top_betweenness=[dict(id=n, **graph.nodes[n]) for n in sorted(graph, key=lambda n: -between[n])[:10]])


def main():
    with SOURCE.open(encoding='utf-8', newline='') as f:
        graph, verses, records = build_graph(list(csv.DictReader(f)))
    report = analyze(graph)
    report['source_sha256'] = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    (ROOT / 'shams-network-analysis.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    payload = dict(stats=report, verses=verses, records=records,
                   nodes=[dict(id=n, **d) for n, d in graph.nodes(data=True)],
                   links=[dict(source=a, target=b, **d) for a, b, d in graph.edges(data=True)])
    path = ROOT / 'shams-network.html'
    html = path.read_text()
    start = '<script type="application/json" id="sn-data">'
    before, tail = html.split(start, 1)
    _, after = tail.split('</script>', 1)
    data = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')
    html = before + start + data + '</script>' + after
    assert len(html.encode()) < 1_048_576
    path.write_text(html)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
