"""Local, read-only candidate search. No model, network, or evidence writes."""
import json
import re
import time
from collections import OrderedDict
from threading import Lock
from typing import Annotated, Literal

import pymupdf
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .files import parser_lock
from .store import uid

Term = Annotated[str, Field(min_length=1, max_length=80)]


class Scan(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    ids: list[Term] = Field(min_length=1, max_length=50)
    metric: Term
    aliases: list[Term] = Field(default_factory=list, max_length=12)
    attachments: Literal['main', 'all'] = 'main'
    limit: int = Field(default=5, ge=1, le=20)

    @field_validator('ids')
    @classmethod
    def unique(cls, ids):
        if len(set(ids)) != len(ids):
            raise ValueError('不要重复选择同一篇论文。')
        return ids


# These are excerpts, not converted or inferred quantities. Keep denominators intact.
_NUMBER = (r'(?:[+−±-]\s*)?(?:\d+(?:\.\d+)?|\.\d+)'
           r'(?:[eE][+−-]?\d+|\s*[×x]\s*10\s*\^?\s*[+−-]?\s*\d+)?')
_TARGET = re.compile(r'(?:\btarget(?: value)?(?: of| is| was)?|(?:设计)?目标值?(?:为|是)?)\s*[:：=]?\s*$',
                     re.IGNORECASE)
QUANTITY = re.compile(
    r'(?<![a-zA-Z0-9.])(?:(?i:(?:no )?(?:less|more) than|at (?:least|most)|up to|below|above|'
    r'不超过|不低于|不高于|大于|小于|低于|高于|至少|至多|[<>]=?|[~≈≤≥∼])\s*)?'
    rf'(?P<measure>{_NUMBER}(?:\s*(?:[–—−±-]|to)\s*{_NUMBER})?\s*'
    r'(?:dBm?|[fpnuμµmkMGT]?(?:Hz|W|V|A|J|s|m|F|rad)|°C|°|%|K|bits?|[kMGT]?b(?:it)?/s)'
    r'(?:\s*/\s*[a-zA-Zμµπ°]+(?:[²³]|\^-?\d+)?)*)(?![a-zA-Z/])'
)


def is_target(match):
    return bool(_TARGET.search(match.string, 0, match.start()))


_BOUNDARY = re.compile(r'(?<=[.!?。！？;；])\s+|(?<=[。！？；])')
_REFERENCES = re.compile(r'[■▪◼]?\s*(?:references|bibliography|参考文献)\s*[:：]?', re.IGNORECASE)
_APPENDIX = re.compile(r'(?:appendix|supplementary (?:material|information)|supporting information)\b|附录', re.IGNORECASE)
_COMMON = {
    '插入损耗': ['insertion losses', 'IL'], '串扰': ['cross-talk', 'cross talk'],
    '调谐功耗': ['tuning power', 'power consumption'], '矩阵规模': ['matrix size', 'mesh size'],
    '带宽': ['bandwidth'], '旁瓣抑制': ['side-lobe suppression', 'sidelobe suppression'],
    '制造工艺': ['fabrication process'], '校准方法': ['calibration method'],
}


def _pattern(item):
    from .ai import OPTICS

    terms = [item.metric, *item.aliases, *_COMMON.get(item.metric, [])]
    terms.extend(en for en, zh in OPTICS.items() if zh == item.metric)
    expressions = []
    for term in dict.fromkeys(terms):
        pattern = re.escape(term)
        if re.match('[a-zA-Z0-9]', term):
            pattern = r'(?<![a-zA-Z0-9])' + pattern
        if re.search('[a-zA-Z0-9]$', term):
            pattern += r'(?![a-zA-Z0-9])'
        # Ignore addresses, name fragments, IL-10, and split words such as il-lumination.
        if term == 'IL':
            pattern = f'(?-i:{pattern})(?![-’])'
        expressions.append(pattern)
    return re.compile('|'.join(expressions), re.IGNORECASE)


def _excerpts(text, pattern):
    text = ' '.join(text.split())
    for sentence in _BOUNDARY.split(text):
        last = -1
        for match in pattern.finditer(sentence):
            if match.start() < last:
                continue
            left, last = max(0, match.start()-145), match.end()+245
            # Do not cut off a sign or unit at a context boundary.
            if left and ' ' in sentence[left:match.start()]:
                left = sentence.index(' ', left, match.start()) + 1
            if last < len(sentence) and ' ' in sentence[match.end():last]:
                last = sentence.rindex(' ', match.end(), last)
            quote = sentence[left:last].strip()
            if not quote or not quote.isprintable():
                continue
            # Don't propose a bare abbreviation with no supporting optical unit.
            if match[0] == 'IL' and 'dB' not in quote:
                continue
            values, targets = [], []
            for quantity in QUANTITY.finditer(quote):
                group = targets if is_target(quantity) else values
                if quantity[0] not in group:
                    group.append(quantity[0])
            score = 2 if any('dB' in v for v in values) else 1 if values else 0
            yield score, {'quote': quote, 'quantities': values[:12], 'targets': targets[:12],
                          'clipped': left > 0 or last < len(sentence)}


def _scan_one(db, pid, item, pattern):
    result = {'pid': pid, 'hits': [], 'status': 'unavailable', 'limited': False}
    if not db.execute('SELECT 1 FROM active_papers WHERE id=?', (pid,)).fetchone():
        return result
    docs = db.execute('''SELECT id,filename,part FROM active_docs WHERE pid=?
        AND (part='main' OR (? AND (part LIKE 'version:%' OR part='supp' OR part LIKE 'supp:%')))
        ORDER BY part='main' DESC,id''', (pid, item.attachments == 'all')).fetchall()
    if not docs:
        return {**result, 'status': 'missing'}
    found, readable, incomplete = [], False, False

    def collect(text, page, block):
        nonlocal readable
        if not text.strip():
            return
        readable = True
        for score, excerpt in _excerpts(text, pattern):
            if any(h['quote'] == excerpt['quote'] and h['doc'] == doc['id'] and h['page'] == page
                   and h['block'] == block for _, h in found):
                continue
            hit = {'doc': doc['id'], 'block': block, 'page': page, **excerpt}
            found.append((score, hit))
            if len(found) > item.limit:
                result['limited'] = True
                found.sort(key=lambda pair: -pair[0])
                found.pop()

    for doc in docs:
        if doc['filename'].lower().endswith('.pdf'):
            raw = db.execute('SELECT raw FROM docs WHERE id=?', (doc['id'],)).fetchone()[0]
            try:
                with parser_lock, pymupdf.open(stream=raw, filetype='pdf') as pdf:
                    if len(pdf) > 500:
                        incomplete = True
                    references = False
                    for n in range(min(500, len(pdf))):
                        body = []
                        for line in pdf[n].get_text().splitlines():
                            if _REFERENCES.fullmatch(line.strip()):
                                references = True
                                continue
                            if references and _APPENDIX.match(line.strip()):
                                references = False
                            if not references:
                                body.append(line)
                        collect('\n'.join(body), n+1, '')
            except (ValueError, RuntimeError, pymupdf.FileDataError):
                incomplete = True
        else:
            blocks = db.execute('SELECT blocks FROM docs WHERE id=?', (doc['id'],)).fetchone()[0]
            for block in json.loads(blocks):
                if block['kind'] != 'reference':
                    collect(block.get('en') or '', None, block['id'])
    result['hits'] = [h for _, h in sorted(found, key=lambda pair: -pair[0])]
    result['status'] = 'found' if found else 'none' if readable else 'unreadable'
    result['limited'] |= incomplete
    return result


def routes(app, shelf):
    # Temporary, library-local links: keep the quote and search terms out of URLs.
    previews = OrderedDict()
    lock = Lock()

    @app.post('/api/evidence/scan')
    def scan(item: Scan):
        pattern = _pattern(item)
        with shelf.db() as db:
            db.execute('BEGIN')
            results = [_scan_one(db, pid, item, pattern) for pid in item.ids]
        with lock:
            now = time.monotonic()
            for result in results:
                for hit in result['hits']:
                    key = uid()
                    hit['source'] = key
                    previews[key] = (now, hit)
            while previews and (len(previews) > 4096 or next(iter(previews.values()))[0] < now - 3600):
                previews.popitem(last=False)
        return results

    @app.get('/api/evidence-source/{key}')
    def preview(key: str):
        with lock:
            created, hit = previews.get(key, (0, None))
        if hit and time.monotonic() - created < 3600:
            with shelf.db() as db:
                row = db.execute('SELECT pid FROM active_docs WHERE id=?', (hit['doc'],)).fetchone()
            if row:
                return {**hit, 'pid': row[0], 'side': 'en', 'region': None}
        raise HTTPException(404, '候选已过期或附件不可用，请重新检索。')
