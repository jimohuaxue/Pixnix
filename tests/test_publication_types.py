from io import BytesIO

import pytest
from docx import Document
from fastapi.testclient import TestClient

from pixnix import citations, discovery
from pixnix.app import create_app


@pytest.mark.parametrize(('bib','item','ris','csl','container'), [
    ('inproceedings','conference','CPAPER','paper-conference','booktitle'),
    ('article','journal','JOUR','article-journal','journal'),
    ('phdthesis','phdthesis','THES','thesis','school'),
    ('mastersthesis','mastersthesis','THES','thesis','school'),
    ('book','book','BOOK','book','publisher'),
    ('incollection','chapter','CHAP','chapter','booktitle'),
    ('techreport','report','RPRT','report','institution'),
    ('misc','preprint','UNPB','article','publisher'),
])
def test_publication_roundtrip(bib,item,ris,csl,container):
    extra = ',eprint={1511.06464v1},archivePrefix={arXiv}' if item=='preprint' else ''
    source = f'@{bib}{{Lee:2025-a, title={{Visible light}}, author={{Lee, Jane}}, year={{2025}}, {container}={{Test Venue}}{extra}}}'
    p, = discovery.import_records(source, 'bib')
    assert p['itemType']==item and p['citeKey']=='Lee:2025-a'
    text = discovery.export_records([p], 'ris')
    assert text.startswith('TY  - '+ris)
    restored, = discovery.import_records(text,'ris')
    assert restored['itemType']==item and restored['citeKey']==p['citeKey']
    output = discovery.export_records([restored],'bib')
    assert output.startswith('@'+bib+'{Lee:2025-a,')
    assert container+' = {Test Venue}' in output
    if item=='preprint':
        assert '1511.06464v1' in output and 'arXiv' in output
    record = citations._record(citations._fields(restored),'x')
    assert record['type']==csl
    assert 'Test Venue' in (record.get('container-title'),record.get('publisher'))


def test_conference_api_and_docx(tmp_path):
    bib = b'@inproceedings{a17,title={Waveguides},author={Lee, Jane},booktitle={Photonics Forum},publisher={PMLR},year={2025},pages={50--56}}'
    with TestClient(create_app(tmp_path),base_url='http://localhost:7331',headers={'X-Pixnix':'1'}) as c:
        pid,=c.post('/api/import',files={'file':('test.bib',bib)}).json()['ids']
        updated=c.patch('/api/papers/'+pid,json={'favorite': True}).json()
        assert updated['itemType']=='conference' and updated['citeKey']=='a17'
        exported=c.post('/api/export/bib',json={'ids':[pid]}).text
        assert '@inproceedings{a17,' in exported and 'publisher = {PMLR}' in exported
        doc=Document(BytesIO(c.post('/api/word',data={'ids':pid,'style':'ieee'}).raise_for_status().content))
        assert 'Photonics Forum' in ' '.join(p.text for p in doc.paragraphs)
        assert c.patch('/api/papers/'+pid,json={'citeKey':'abc},\n@book{x'}).is_error
        assert c.patch('/api/papers/'+pid,json={'itemType':'typo'}).is_error


def test_duplicate_export_keys_and_crossref_type():
    rows=[{'title':t,'citeKey':k} for t,k in [('A','Lee'),('B','Lee'),('C','Lee-2')]]
    text=discovery.export_records(rows,'bib')
    parsed=discovery.import_records(text,'bib')
    keys=[p['citeKey'] for p in parsed]
    assert len(set(keys))==3 and keys[0]=='Lee' and keys[2]=='Lee-2'
    assert discovery._work({'type':'proceedings-article','title':['Optics']})['itemType']=='conference'


def test_journal_with_arxiv_id_stays_journal_and_keeps_publication_key():
    raw = '@article{smith2026,title={Results},journal={IEEE},archivePrefix={arXiv},eprint={2401.12345v1}}'
    paper, = discovery.import_records(raw,'bib')
    assert paper['itemType']=='journal'
    saved, = discovery.import_records(discovery.export_records([paper],'ris'),'ris')
    assert (saved['citeKey'],saved['archive'],saved['eprint'])==('smith2026','arXiv','2401.12345v1')


def test_conference_does_not_export_as_journal_in_gb_or_bib():
    work={'title':'Circuit','itemType':'conference','year':'2025','journal':'SPIE'}
    assert '[C]' in citations.format_refs([work],'gb7714')['entries'][0]
    assert 'booktitle' in discovery.export_records([work],'bib')
    with pytest.raises(ValueError):
        discovery.export_records([work, None],'bib')
