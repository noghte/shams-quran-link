"""Local Arabic quotation and Persian semantic search for the Moulavi citation review."""
import csv
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from openai import OpenAI
from sklearn.feature_extraction.text import TfidfVectorizer

from jev import http

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'pilot-output'
QURAN = OUT / 'quran'
AR, FA, CLEAN = 'quran-uthmani', 'fa.fooladvand', 'quran-simple-clean'
MODEL = 'text-embedding-3-large'
MAP = str.maketrans({'ي':'ی','ى':'ی','ك':'ک','أ':'ا','إ':'ا','ٱ':'ا','ـ':None})


def normalized(text):
    text = unicodedata.normalize('NFC', text).translate(MAP)
    text = ''.join(c for c in text if unicodedata.category(c) not in ('Mn', 'Cf') or c == '\u200c')
    return ' '.join(re.findall(r'[^\W\d_]+', text))


BASMALA = ['بسم', 'الله', 'الرحمن', 'الرحیم']


def strip_basmala(ref, text):
    """alquran.cloud's Uthmani text prefixes ayah 1 of surahs 2-114 with the Basmala, which is not part
    of the ayah (and which Fooladvand does not translate). Remove it from quoted Arabic."""
    words = text.split()
    if ref.endswith(':1') and ref != '1:1' and normalized(' '.join(words[:4])).split() == BASMALA:
        return ' '.join(words[4:])
    return text


def key(row):
    return f"{row['poem_id']}:{row['couplet_index']}"


def inputs():
    with (ROOT / 'moulavi_couplets.csv').open(encoding='utf-8', newline='') as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        row['hemistichs'] = json.loads(row['hemistichs'])
    if len({key(row) for row in rows}) != len(rows):
        raise ValueError('Duplicate CSV rows')
    return rows


def sources():
    QURAN.mkdir(parents=True, exist_ok=True)
    editions = {}
    for ed in (AR, FA, CLEAN, 'fa.makarem', 'fa.ansarian'):
        path = QURAN / f'{ed}.json'
        if not path.exists():
            with http() as session:
                response = session.get(f'https://api.alquran.cloud/v1/quran/{ed}', timeout=60)
                response.raise_for_status()
                raw = response.content
        else:
            raw = path.read_bytes()
        body = json.loads(raw)
        data = body['data']
        if body['code'] != 200 or data['edition']['identifier'] != ed:
            raise ValueError(f'Unexpected Quran edition {ed}')
        verses = {}
        for i, surah in enumerate(data['surahs'], 1):
            if surah['number'] != i:
                raise ValueError(f'Unordered surah {i}')
            for j, ayah in enumerate(surah['ayahs'], 1):
                if ayah['numberInSurah'] != j or not ayah['text'].strip():
                    raise ValueError(f'Missing ayah {i}:{j}')
                verses[f'{i}:{j}'] = ayah['text']
        if len(data['surahs']) != 114 or len(verses) != 6236:
            raise ValueError(f'Incomplete edition {ed}')
        if not path.exists():
            tmp = path.with_suffix('.tmp')
            tmp.write_bytes(raw)
            tmp.replace(path)
        editions[ed] = verses
    if any(set(v) != set(editions[AR]) for v in editions.values()):
        raise ValueError('Quran editions disagree on verse keys')
    # Only the quoted Uthmani text is corrected; the clean text used for retrieval stays as cached.
    return {k: (editions[CLEAN][k], editions[FA][k], strip_basmala(k, editions[AR][k]),
                editions['fa.makarem'][k], editions['fa.ansarian'][k]) for k in editions[AR]}


def embeddings(texts):
    cache = OUT / 'citation-vectors'
    cache.mkdir(exist_ok=True)
    blocks = []
    tokens = 0
    for start in range(0, len(texts), 256):
        chunk = texts[start:start+256]
        digest = hashlib.sha256(json.dumps([MODEL, 768, chunk], ensure_ascii=False).encode()).hexdigest()
        path = cache / f'{digest}.npz'
        if not path.exists():
            with OpenAI(timeout=100, max_retries=3) as client:
                result = client.embeddings.create(model=MODEL, input=chunk, dimensions=768)
            if [d.index for d in result.data] != list(range(len(chunk))):
                raise ValueError('Embedding indices do not match input')
            temp = path.with_suffix('.tmp')
            with temp.open('wb') as stream:
                np.savez(stream, vectors=np.array([d.embedding for d in result.data], dtype='float32'),
                         tokens=result.usage.total_tokens)
            temp.replace(path)
        with np.load(path) as block:
            vectors = block['vectors']
            if vectors.shape != (len(chunk), 768) or not np.isfinite(vectors).all():
                raise ValueError('Invalid embedding cache')
            blocks.append(vectors)
            tokens += int(block['tokens'])
    print(f'{len(texts)} embeddings, {tokens:,} input tokens including cached vectors', flush=True)
    return np.vstack(blocks)


def phrases(line, n):
    words = line.split()
    return (' '.join(words[i:i+n]) for i in range(len(words)-n+1))


def parallel_verses(verses, selected):
    """Find other ayahs that repeat the wording or describe a similar scene."""
    refs = list(verses)
    texts = [normalized(verses[r][0]) for r in refs]
    occurrences = defaultdict(set)
    for i, text in enumerate(texts):
        for n in (2, 3, 4):
            for phrase in phrases(text, n):
                occurrences[phrase].add(i)
    vectors = TfidfVectorizer(ngram_range=(1, 2)).fit_transform(
        [normalized(verses[r][0]+' '+verses[r][1]) for r in refs])
    neighbors = {}
    for ref in sorted(selected):
        ix = refs.index(ref)
        shared = Counter()
        for n in (2, 3, 4):
            for phrase in set(phrases(texts[ix], n)):
                indices = occurrences[phrase]
                if 2 <= len(indices) <= 10:
                    for j in indices - {ix}:
                        shared[j] += n*n/len(indices)
        similar = (vectors[ix] @ vectors.T).toarray()[0]
        similar[ix] = -1
        repeated = sorted(shared, key=lambda j: (-shared[j], j))[:3]
        neighbors[ref] = list(dict.fromkeys(refs[i] for i in repeated + list(np.argsort(-similar)[:3])))
    return neighbors


def shortlist(rows, verses):
    refs = list(verses)
    corpus = [verses[r][0] + '\n' + verses[r][1] for r in refs]
    queries = [' / '.join(r['hemistichs']) + '\n' + r['meaning'] for r in rows]
    dense = embeddings(corpus)
    query_vecs = embeddings(queries)
    tfidf = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, dtype=np.float32)
    lexical = tfidf.fit_transform([normalized(t) for t in corpus])
    parallel = [normalized(' '.join((verses[r][0], verses[r][1], *verses[r][3:]))) for r in refs]
    chars = TfidfVectorizer(analyzer='char', ngram_range=(3, 5), sublinear_tf=True, dtype=np.float32)
    partial = chars.fit_transform(parallel)
    unique = {}
    for ref, (ar, *_) in verses.items():
        for n in (3, 4):
            for phrase in phrases(normalized(ar), n):
                if unique.setdefault(phrase, ref) != ref:
                    unique[phrase] = None
    results = {}
    for start in range(0, len(rows), 128):
        batch = rows[start:start+128]
        with np.errstate(all='ignore'):
            semantic = query_vecs[start:start+len(batch)] @ dense.T
        if not np.isfinite(semantic).all() or np.max(np.abs(semantic)) > 1.001:
            raise ValueError('Invalid cosine similarities')
        lexical_scores = (tfidf.transform([normalized(t) for t in queries[start:start+len(batch)]]) @ lexical.T).toarray()
        fuzzy = (chars.transform([normalized(r['meaning']) for r in batch]) @ partial.T).toarray()
        for row, sem, lex, char in zip(batch, semantic, lexical_scores, fuzzy):
            matched = defaultdict(list)
            for n in (4, 3):
                for line in row['hemistichs']:
                    for phrase in phrases(normalized(line), n):
                        if unique.get(phrase):
                            matched[unique[phrase]].append([n, phrase, line])
            exact = sorted(matched, key=lambda r: max(m[0] for m in matched[r]), reverse=True)
            semantic_refs = [refs[i] for i in np.argsort(-sem, kind='stable')[:6]]
            lexical_refs = [refs[i] for i in np.argsort(-lex, kind='stable')[:4]]
            char_refs = [refs[i] for i in np.argsort(-char, kind='stable')[:4]]
            ranked = list(dict.fromkeys(exact + semantic_refs[:2] + lexical_refs[:2] + char_refs[:3]
                                        + semantic_refs + lexical_refs + char_refs))
            results[key(row)] = {'refs': ranked[:8], 'exact': dict(matched)}
    return results
