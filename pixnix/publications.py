"""Shared publication semantics. Bibliography keys never replace local paper IDs."""
import re
from typing import NamedTuple


class Kind(NamedTuple):
    bib: str
    ris: str
    csl: str
    marker: str


KINDS = {
    'journal': Kind('article', 'JOUR', 'article-journal', 'J'),
    'conference': Kind('inproceedings', 'CPAPER', 'paper-conference', 'C'),
    'phdthesis': Kind('phdthesis', 'THES', 'thesis', 'D'),
    'mastersthesis': Kind('mastersthesis', 'THES', 'thesis', 'D'),
    'thesis': Kind('thesis', 'THES', 'thesis', 'D'),
    'book': Kind('book', 'BOOK', 'book', 'M'),
    'chapter': Kind('incollection', 'CHAP', 'chapter', 'M'),
    'report': Kind('techreport', 'RPRT', 'report', 'R'),
    'preprint': Kind('misc', 'UNPB', 'article', 'A'),
    'web': Kind('online', 'ELEC', 'webpage', 'EB'),
    'other': Kind('misc', 'GEN', 'document', 'Z'),
}
BIB = {kind.bib: name for name, kind in KINDS.items()}
BIB.update(conference='conference', inbook='chapter', unpublished='preprint', report='report')
RIS = {kind.ris: name for name, kind in KINDS.items()}
RIS.update(CONF='conference', EJOUR='journal', ICOMM='web')
CROSSREF = {
    'proceedings-article':'conference', 'journal-article':'journal', 'posted-content':'preprint',
    'book-chapter':'chapter', 'book':'book', 'monograph':'book', 'report':'report', 'dissertation':'thesis',
}
THESIS = {'mastersthesis':'Master’s thesis', 'phdthesis':'PhD thesis', 'thesis':'Thesis'}


def valid_key(value):
    return isinstance(value, str) and bool(re.fullmatch(r'[\w.:+/-]{1,180}', value))


def export_keys(papers):
    """Do not let a generated key take a later paper's original key."""
    requested = [p.get('citeKey') or '' for p in papers]
    reserved = {k.casefold() for k in requested if valid_key(k)}
    used = set()
    for i, key in enumerate(requested, 1):
        if valid_key(key) and key.casefold() not in used:
            candidate = key
        else:
            base = key if valid_key(key) else f'pixnix{i}'
            candidate = base
            n = 1
            while candidate.casefold() in reserved or candidate.casefold() in used:
                n += 1
                suffix = f'-{n}'
                candidate = base[:180-len(suffix)] + suffix
        used.add(candidate.casefold())
        yield candidate
