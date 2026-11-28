"""Shared OpenRouter Decisions client for the Ganjoor scripts."""
import os

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

JEV = 'typesafe/jev-1.14'
QUESTION = ('Does the Persian couplet contain a distinctive quotation, image or event that could '
            'be traced to a particular Quran verse? Use the hemistichs as evidence and the '
            'meaning as a clue. Generic spiritual or religious language alone is insufficient.')


def http():
    session = requests.Session()
    retries = Retry(total=2, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504),
                    allowed_methods={'GET', 'POST'}, respect_retry_after_header=True)
    session.mount('https://', HTTPAdapter(max_retries=retries))
    return session


def decisions(session, state, questions):
    response = session.post('https://openrouter.ai/api/alpha/decisions', timeout=40,
                            headers={'Authorization': 'Bearer ' + os.environ['OPENROUTER_API_KEY']},
                            json={'model': JEV, 'state': state, 'questions': questions})
    response.raise_for_status()
    return response.json()
