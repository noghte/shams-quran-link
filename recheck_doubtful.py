"""Second look at the links the blind review did not confirm (verdict != confirmed).

Not blind: each judge sees the whole poem, the cited couplet, the cited ayah, every ayah the blind review
preferred, and their neighbours, all labelled with their references and with Fooladvand's translation, plus
the blind reviewer's own reason. It rules on each link: keep it, replace the ayah, keep it and add another,
or drop it. Claude Opus 5.5 at max effort decides; Claude Sonnet 5.5 gives an independent second opinion.
Where they disagree the link is left for a human.

Writes enrichment/review/recheck.jsonl (one record per link and judge, cached and resumable).
Usage: .venv-enrich/bin/python recheck_doubtful.py [--workers N]
"""
import argparse
import json
import sqlite3
from typing import Literal, Optional

import anthropic
from pydantic import BaseModel, Field

import review_opus as R
from enrich_opus import DB, api_key

JUDGES = [('claude-opus-5-5', 'max'), ('claude-sonnet-5-5', 'high')]
PATH = R.OUT / 'recheck.jsonl'


class Ruling(BaseModel):
    verdict: Literal['keep', 'replace', 'keep_and_add', 'drop'] = Field(
        description='keep: the cited ayah is right; replace: another ayah is the one cited; '
                    'keep_and_add: the cited ayah is right and the couplet equally draws on a second; '
                    'drop: the couplet does not specifically draw on any of these ayahs')
    ref: Optional[str] = Field(description='surah:ayah of the replacing or added ayah; null for keep and drop')
    relation: Optional[Literal['quotation', 'paraphrase', 'allusion']] = Field(
        description='how the couplet takes up the ayah it is finally linked to; null for drop')
    confidence: Literal['high', 'medium', 'low']
    reason_en: str = Field(description='two or three sentences naming the decisive words in the couplet and the ayah')
    reason_fa: str = Field(description='the same reason in Persian, one or two sentences')


SYSTEM = """You are an exacting scholar of the Quran and of Rumi's Divan-e Shams, adjudicating disputed \
Quranic citations. A citation was found for a couplet and a blind reviewer, who saw the cited ayah shuffled \
among others, did not confirm it cleanly: it preferred another ayah, found two equally fitting, or found \
the link weak. Decide on the evidence of the texts alone. A citation needs the couplet to point to THAT \
specific ayah: its distinctive wording, or an unmistakable moment of its story or image. A general idea \
shared by many ayahs is not a citation. When a story spans consecutive ayahs, choose the one whose words or \
moment the couplet actually takes up; choose keep_and_add only when the couplet clearly uses both. Dropping \
a link is a normal, correct outcome. Be brief and concrete."""


def prompt(corp, poem, row, v):
    ref = row['ref']
    alts = [p['ref'] for p in json.loads(v['other_picks'])] + ([v['outside_ref']] if v['outside_ref'] else [])
    refs = []
    for r in [ref, *alts]:
        if r in corp.pos:
            refs += [r, *corp.neighbours(r)]
    refs = list(dict.fromkeys(refs))
    show = '\n'.join(f'[{r}]{" (cited)" if r == ref else ""} {R.ayah_text(corp.uth, r)}\n     ترجمهٔ فولادوند: {corp.fool[r][1]}'
                     for r in refs)
    return (f"Poem (Divan-e Shams, {row['url'].rsplit('/', 1)[1]}), couplets numbered from 0:\n{poem}\n\n"
            f"Disputed link: couplet [{row['couplet']}] «{row['couplet_text']}» → {ref}"
            f" (words the finder relied on: «{row['span']}»).\n\n"
            f"The blind reviewer's verdict: {v['verdict']}; it picked {', '.join(alts) or 'nothing else'}. "
            f"Its reason: {v['reviewer_reason']}\n\nAyahs:\n{show}\n\nRule on this link.")


def judge(client, model, effort, user):
    # streamed, so a long answer at max effort does not sit on an idle connection until it drops
    with client.beta.messages.stream(
            model=model, max_tokens=32000,
            system=[{'type': 'text', 'text': SYSTEM, 'cache_control': {'type': 'ephemeral'}}],
            messages=[{'role': 'user', 'content': user}], output_format=Ruling, output_config={'effort': effort},
            betas=['server-side-fallback-2026-07-01'], fallbacks='default') as stream:
        msg = stream.get_final_message()
    with R.LOCK:
        R.USAGE['calls'] += 1
        R.USAGE['input'] += msg.usage.input_tokens
        R.USAGE['output'] += msg.usage.output_tokens
    if msg.stop_reason in ('refusal', 'max_tokens'):
        raise RuntimeError(f'{msg.stop_reason}: {msg.stop_details}')
    return msg.parsed_output, msg.model


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=6)
    args = ap.parse_args()
    verdicts = [v for v in json.load((R.OUT / 'verdicts.json').open()) if v['verdict'] != 'confirmed']
    done = R.done_ids(PATH)
    corp = R.Corpus()
    con = sqlite3.connect(f'file:{DB}?mode=ro', uri=True, check_same_thread=False)
    client = anthropic.Anthropic(api_key=api_key())
    jobs = []
    for v in verdicts:
        key = f"{v['poem_id']}:{v['couplet']}:{v['ref']}"
        poem = R.poem_text(con, v['poem_id'], [(v['couplet'], v['couplet_text'].split(' / '))]) or v['couplet_text']
        user = prompt(corp, poem, v, v)
        for model, effort in JUDGES:
            if f'{key}|{model}' not in done:
                jobs.append((key, v, model, effort, user))

    def run(job):
        key, v, model, effort, user = job
        out, answered = judge(client, model, effort, user)
        R.append(PATH, dict(id=f'{key}|{model}', link=key, model=model, answered_by=answered, effort=effort,
                            blind=v['verdict'], **out.model_dump()))

    print(f'{len(verdicts)} links, {len(jobs)} calls to make')
    R.run_pool(run, jobs, args.workers, 'recheck')
    print('calls', R.USAGE['calls'], 'input', R.USAGE['input'], 'output', R.USAGE['output'])


if __name__ == '__main__':
    main()
