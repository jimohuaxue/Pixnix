"""Original, deterministic offline samples for the reader and import API."""

import hashlib
import io
import re
import struct
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from pixnix.app import create_app
from pixnix.files import attach
from pixnix.store import Shelf


def _zip(entries):
    out = io.BytesIO()
    with ZipFile(out, 'w') as archive:
        for name, value in entries.items():
            info = ZipInfo(name)  # fixed timestamp
            if name != 'mimetype':
                info.compress_type = ZIP_DEFLATED
            archive.writestr(info, value)
    return out.getvalue()


def _panel(n, fmt='PNG'):
    out = io.BytesIO()
    image = Image.new('RGB', (640, 880), {1: '#a5dae0', 2: '#ffc594', 10: '#23345a'}[n])
    draw = ImageDraw.Draw(image)
    draw.ellipse((220, 120, 420, 320), fill='#fff5ca')
    draw.polygon([(0, 570), (320, 350), (640, 570), (640, 880), (0, 880)], fill='#15635e')
    draw.text((320, 690), f'TIDE   /   {n:02}', font_size=54, anchor='mm', fill='white')
    image.save(out, fmt)
    return out.getvalue()


def cbz():
    return _zip({
        'ComicInfo.xml': '<ComicInfo><Title>Tide Panels</Title><Writer>Lin Yu</Writer></ComicInfo>',
        'art/p10.png': _panel(10), 'art/p2.JPG': _panel(2, 'JPEG'), 'art/p1.png': _panel(1),
        'art/readme.txt': 'Not a page',
    })


def epub(*, first=None, **extra):
    return _zip({
        'mimetype': 'application/epub+zip',
        'META-INF/container.xml': '''<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
            <rootfiles><rootfile full-path="OEBPS/book.opf" media-type="application/oebps-package+xml"/>
            </rootfiles></container>''',
        'OEBPS/book.opf': '''<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
            <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
              <dc:title>潮汐手记</dc:title><dc:creator>林雨</dc:creator><dc:creator>苏晴</dc:creator>
              <dc:publisher>海岸书屋</dc:publisher><dc:date>2025-08-10</dc:date>
            </metadata><manifest>
              <item id="b" href="Text/01.xhtml" media-type="application/xhtml+xml"/>
              <item id="a" href="Text/02%20first.xhtml" media-type="application/xhtml+xml"/>
              <item id="art" href="Art/sun%20rise.jpg" media-type="image/jpeg"/>
              <item id="moon" href="Art/moon.png" media-type="image/png"/>
            </manifest><spine><itemref idref="a"/><itemref idref="b"/></spine></package>''',
        'OEBPS/Text/01.xhtml': '''<html xmlns="http://www.w3.org/1999/xhtml">
            <head><title>Night</title></head><body><h2>第二章 灯塔</h2>
            <svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">
            <image xlink:href="../Art/moon.png"/></svg><p>灯光穿过薄雾。</p></body></html>''',
        'OEBPS/Text/02 first.xhtml': first if first is not None else '''<!DOCTYPE html>
            <html xmlns="http://www.w3.org/1999/xhtml"><head><title>Day</title></head><body>
            <h1>第一章 <span>潮声</span></h1><p>海风吹过<em>白色</em>的帆。
            <img alt="日出" src="../Art/sun%20rise.jpg#view"/>退潮后，沙滩上留下星星。</p>
            </body></html>''',
        'OEBPS/Art/sun rise.jpg': _panel(2, 'JPEG'), 'OEBPS/Art/moon.png': _panel(10),
        **extra,
    })


def mobi(compression=2, *, encryption=0, trailers=False, body=None, cover=None):
    # Split a UTF-8 character across records. The second record exercises both
    # PalmDOC's space + letter shorthand and an overlapping distance-2 copy.
    start = '<html><body><h1>第一章 归航</h1><p>小船穿过云'.encode()
    text = [start[:-1], start[-1:] + '海。</p><img recindex="00001"><p>Go lalalala!</p></body></html>'.encode()]
    if body is not None:
        text = [b'<html><body>', body.encode() + b'</body></html>']
    total = sum(map(len, text))
    if compression == 2:
        def pack(data):
            return b''.join(bytes((1, c)) if c > 127 else bytes((c,)) for c in data)
        text = [pack(t).replace(b' lalalala', b'\xeca\x80\x13') for t in text]
    if trailers:
        text = [t + b'\x00xx\x83' for t in text]  # zero overlap, then a three-byte index trailer
    head = bytearray(16 + 232)
    struct.pack_into('>HHIHHH', head, 0, compression, 0, total, len(text), 4096, encryption)
    struct.pack_into('>4s5I', head, 16, b'MOBI', 232, 2, 65001, 42, 6)
    struct.pack_into('>I', head, 80, 3)
    struct.pack_into('>I', head, 108, 4)  # leave one non-image record before the JPEG
    struct.pack_into('>I', head, 128, 0x40)
    struct.pack_into('>I', head, 168, 0xffffffff)
    if trailers:
        struct.pack_into('>H', head, 242, 3)
    author = '周林'.encode()
    extra = struct.pack('>4sIIII', b'EXTH', 20 + len(author), 1, 100, 8 + len(author)) + author
    if cover is not None:
        extra = struct.pack('>4sIIIII', b'EXTH', 24, 1, 201, 12, cover)
    extra += b'\0' * (-len(extra) % 4)
    title = '云海航线'.encode()
    struct.pack_into('>II', head, 84, len(head) + len(extra), len(title))
    records = [head + extra + title, *text, b'index', _panel(1, 'JPEG')]
    if cover is not None:
        records.append(_panel(10))
    pdb = bytearray(78)
    pdb[:4] = b'Sky!'
    pdb[60:68] = b'BOOKMOBI'
    struct.pack_into('>H', pdb, 76, len(records))
    offset = 78 + 8 * len(records) + 2
    for i, record in enumerate(records):
        pdb.extend(struct.pack('>II', offset, 2 * i))
        offset += len(record)
    return bytes(pdb) + b'\0\0' + b''.join(records)


@pytest.fixture
def api(tmp_path):
    with TestClient(create_app(tmp_path), base_url='http://localhost:7331', headers={'X-Pixnix': '1'}) as c:
        yield c


def _upload(api, name, data, **form):
    return api.post('/api/files', files={'file': (name, data)}, data=form)


def _detail(api, paper):
    return api.get('/api/papers/' + paper['id']).raise_for_status().json()['docs']


def _image(api, doc, block):
    assert re.fullmatch(r'[a-zA-Z0-9_-]+\.(png|jpg|gif|webp)', block['img'])
    assert (block['width'], block['height']) == (640, 880)
    return api.get(f"/api/docs/{doc['id']}/image/{block['img']}").raise_for_status()


def _cover_epub(properties='cover-image', href='../front%20art.png#cover', *, meta='', art=None,
                first='<p>Text</p>', **extra):
    opf = f'''<package xmlns="http://www.idpf.org/2007/opf">
        <metadata>{meta}</metadata>
        <manifest>
          <item id="a" href="Text/02%20first.xhtml" media-type="application/xhtml+xml"/>
          <item id="unique" href="{href}" media-type="image/png" properties="{properties}"/>
        </manifest><spine><itemref idref="a"/></spine></package>'''
    return epub(first=first, **{'OEBPS/book.opf': opf, 'front art.png': _panel(1) if art is None else art, **extra})


def _check_cover(api, did, color):
    response = api.get(f'/api/docs/{did}/book-cover')
    assert response.status_code == 200
    assert response.headers['content-type'] == 'image/jpeg'
    with Image.open(io.BytesIO(response.content)) as image:
        assert image.format == 'JPEG' and max(image.size) <= 320
        assert image.width / image.height == pytest.approx(640 / 880, abs=.01)
        assert image.getpixel((5, 5)) == pytest.approx(color, abs=4)


@pytest.mark.parametrize('extension,properties,meta', [
    ('epub', 'other cover-image', ''), ('EQUB', '', '<meta name="cover" content="unique"/>'),
])
def test_declared_cover_outside_spine_beats_first_figure(api, extension, properties, meta):
    raw = _cover_epub(properties, meta=meta, first='<img src="../Art/moon.png"/>')
    paper = _upload(api, 'edition.' + extension, raw).raise_for_status().json()
    doc, = _detail(api, paper)
    figure, = doc['blocks']
    assert _image(api, doc, figure).content == _panel(10)
    _check_cover(api, doc['id'], (165, 218, 224))
    assert api.get(f"/api/docs/{doc['id']}/file").content == raw
    assert _detail(api, paper) == [doc] and api.get('/api/papers').json() == [paper]
    api.delete(f"/api/papers/{paper['id']}").raise_for_status()
    assert api.get(f"/api/docs/{doc['id']}/book-cover").status_code == 404


def test_epub2_guide_uses_only_local_raster_in_cover_page(api):
    raw = epub(**{
        'OEBPS/book.opf': '''<package version="2.0"><manifest>
            <item id="a" href="Text/01.xhtml" media-type="application/xhtml+xml"/>
            <item id="front" href="Text/intro.xhtml" media-type="application/xhtml+xml"/>
            </manifest><spine><itemref idref="a"/></spine>
            <guide><reference type="cover" href="Text/intro.xhtml#page"/></guide></package>''',
        'OEBPS/Text/intro.xhtml': '''<html><body><img src="https://invalid.example/art"/>
            <svg xmlns:xlink="http://www.w3.org/1999/xlink"><image xlink:href="../Art/sun%20rise.jpg"/>
            </svg></body></html>''',
    })
    paper = _upload(api, 'edition.epub', raw).raise_for_status().json()
    _check_cover(api, paper['docs'][0]['id'], (255, 197, 148))


@pytest.mark.parametrize('name,raw,color', [
    ('comic.CBZ', cbz(), (165, 218, 224)),
    ('story.epub', epub(), (255, 197, 148)),
    ('story.equb', _cover_epub(art=b'not a PNG', first='<img src="../Art/moon.png"/>'), (35, 52, 90)),
    ('novel.mobi', mobi(), (165, 218, 224)),
], ids=['comic', 'first-in-spine', 'bad-declaration', 'mobi'])
def test_first_reading_image_is_cover_fallback(api, name, raw, color):
    paper = _upload(api, name, raw).raise_for_status().json()
    _check_cover(api, paper['docs'][0]['id'], color)


@pytest.mark.parametrize('offset,color', [(1, (35, 52, 90)), (0xffffffff, (165, 218, 224))])
def test_mobi_cover_record_need_not_be_in_text(api, offset, color):
    raw = mobi(cover=offset, body='<p>Only text</p>')
    paper = _upload(api, 'novel.mobi', raw).raise_for_status().json()
    did = paper['docs'][0]['id']
    _check_cover(api, did, color)
    assert api.get(f'/api/docs/{did}/file').content == raw


def test_legacy_assets_follow_block_order_without_an_original(api, tmp_path):
    shelf = Shelf(tmp_path)
    with shelf.db(True) as db:
        pid = shelf.save(db, {'title': 'Panels', 'itemType': 'book'})['id']
        blocks = [{'id': 'start', 'kind': 'heading', 'en': 'Start'},
                  {'id': 'b1', 'kind': 'figure', 'img': 'z.jpg'}, {'id': 'b2', 'kind': 'figure', 'img': 'a.jpg'}]
        did = attach(db, pid, 'main', 'comic.cbz', None, {'blocks': blocks}, {'z.jpg': _panel(1), 'a.jpg': _panel(2)})
    _check_cover(api, did, (165, 218, 224))


def test_no_assets_skips_even_corrupt_saved_blocks(api, tmp_path):
    paper = _upload(api, 'text.epub', _cover_epub('')).raise_for_status().json()
    did = paper['docs'][0]['id']
    with Shelf(tmp_path).db(True) as db:
        db.execute('UPDATE docs SET blocks=? WHERE id=?', ('invalid', did))
    assert api.get(f'/api/docs/{did}/book-cover').status_code == 204


def test_cover_rejects_unsafe_or_absent_art_in_existing_books(api, tmp_path):
    wide = io.BytesIO()
    Image.new('L', (33000, 1)).save(wide, 'PNG')
    animated = io.BytesIO()
    Image.new('L', (16, 16)).save(animated, 'GIF', save_all=True, append_images=[Image.new('L', (16, 16), 255)])
    # Bypass import validation to exercise the preview boundary on legacy data.
    samples = {
        'absent.epub': _cover_epub(''),
        'remote.epub': _cover_epub(href='https://invalid.example/front.png'),
        'unc.equb': _cover_epub(href='//invalid.example/front.png'),
        'uri.epub': _cover_epub(href='file%3A///front%20art.png'),
        'escape.epub': _cover_epub(href='../%2e%2e/front%20art.png'),
        'traversal.epub': _cover_epub(**{'../bad': b''}),
        'entity.epub': _cover_epub(**{'OEBPS/book.opf': '<!DOCTYPE a [<!ENTITY a "x">]><package/>'}),
        'broken.epub': b'not a ZIP',
        'active.epub': _cover_epub(art=b'<svg><script>alert(1)</script></svg>'),
        'animated.epub': _cover_epub(art=animated.getvalue()),
        'wide.epub': _cover_epub(art=wide.getvalue()),
        'locked.mobi': mobi(encryption=2),
        'invalid.mobi': mobi()[:90],
        'other.txt': _cover_epub(),
    }
    shelf = Shelf(tmp_path)
    for name, raw in samples.items():
        with shelf.db(True) as db:
            pid = shelf.save(db, {'title': name, 'itemType': 'book'})['id']
            did = attach(db, pid, 'main', name, raw, {'blocks': [{'id': 'b-1', 'kind': 'text', 'en': 'Text'}]})
        result = api.get(f'/api/docs/{did}/book-cover')
        assert result.status_code == 204 and result.content == b'', name
        assert api.get(f'/api/docs/{did}/file').content == raw


def test_attaching_first_book_moves_existing_folder_to_shelf(api):
    record = api.post('/api/papers', json={'title':'Collected', 'collection':'经典'}).raise_for_status().json()
    result = _upload(api, 'story.epub', epub(), pid=record['id']).raise_for_status().json()
    assert result['bookCollection'] == '经典' and result['collection'] == ''
    assert api.request('DELETE', '/api/collections', json={'path':'经典'}).is_success


def test_legacy_book_collection_survives_upgrade_and_move(api, tmp_path):
    item = _upload(api, 'story.EQUB', epub()).raise_for_status().json()
    shelf = Shelf(tmp_path)
    with shelf.db(True) as db:
        db.execute("INSERT INTO collections VALUES('经典')")
        db.execute("UPDATE papers SET meta=json_remove(json_set(meta,'$.collection','经典'),'$.bookCollection') WHERE id=?",
                   (item['id'],))
    with TestClient(create_app(tmp_path), base_url='http://localhost:7331', headers={'X-Pixnix': '1'}) as restarted:
        path = '/api/papers/'+item['id']
        assert restarted.get(path).json().get('bookCollection') == '经典'
        assert restarted.request('DELETE', '/api/collections', json={'path':'经典'}).is_success
        assert restarted.get(path).json()['bookCollection'] == '经典'
        assert restarted.post('/api/organize', json={'ids':[item['id']], 'collection':'论文'}).is_error
        restarted.post('/api/organize', json={'ids':[item['id']], 'bookCollection':'小说'}).raise_for_status()
        assert restarted.get(path).json()['bookCollection'] == '小说'
        assert not restarted.get('/api/collections').json()
        assert restarted.get('/api/docs/'+item['docs'][0]['id']+'/file').content == epub()


def test_cbz_numeric_order_assets_and_book_record(api, tmp_path):
    raw = cbz()
    project = api.post('/api/projects', json={'name': 'Art'}).raise_for_status().json()['id']
    result = _upload(api, 'pages.CBZ', raw, project=project, collection='Books', tags=['comic'])
    assert result.status_code == 200, result.text
    paper = result.json()
    assert (paper['itemType'], paper['title'], paper['authors']) == ('book', 'Tide Panels', 'Lin Yu')
    # The v1.7 form field still categorizes the book, not a phantom paper.
    assert paper['bookCollection'] == 'Books' and paper['tags'] == ['comic']
    assert not paper['collection'] and not api.get('/api/collections').json()
    assert api.get('/api/projects').json()[0]['ids'] == [paper['id']]
    doc, = _detail(api, paper)
    assert doc['filename'] == 'pages.CBZ' and doc['pages'] == 0
    assert api.get(f"/api/docs/{doc['id']}/file").content == raw
    with Shelf(tmp_path).db() as db:
        digest, = db.execute('SELECT digest FROM doc_hashes WHERE did=?', (doc['id'],)).fetchone()
        assert digest == hashlib.sha256(raw).hexdigest()
    blocks = doc['blocks']
    assert [b['kind'] for b in blocks] == ['figure'] * 3
    assert len({b['id'] for b in blocks}) == 3
    for block, n, fmt in zip(blocks, (1, 2, 10), ('PNG', 'JPEG', 'PNG'), strict=True):
        assert block['en'] == block['zh'] == '' and block['label']
        img = _image(api, doc, block)
        assert img.headers['content-type'] == 'image/' + fmt.lower()
        assert img.content == _panel(n, fmt)


@pytest.mark.parametrize('suffix', ['epub', 'EQUB'])
def test_epub_spine_inline_text_svg_and_search(api, suffix):
    raw = epub()
    result = _upload(api, 'story.' + suffix, raw)
    assert result.status_code == 200, result.text
    paper = result.json()
    assert (paper['title'], paper['authors'], paper['itemType']) == ('潮汐手记', '林雨; 苏晴', 'book')
    assert (paper['publisher'], paper['published'], paper['year']) == ('海岸书屋', '2025-08-10', '2025')
    assert api.get('/api/papers').json() == [paper]
    doc, = _detail(api, paper)
    blocks = doc['blocks']
    assert doc['pages'] == 0 and len({b['id'] for b in blocks}) == len(blocks)
    assert all(b['label'] and b['zh'] == '' for b in blocks)
    assert [(b['kind'], b['en']) for b in blocks] == [
        ('heading', '第一章 潮声'), ('text', '海风吹过白色的帆。'), ('figure', '日出'),
        ('text', '退潮后，沙滩上留下星星。'), ('heading', '第二章 灯塔'),
        ('figure', ''), ('text', '灯光穿过薄雾。'),
    ]
    assert [blocks[i]['level'] for i in (0, 4)] == [1, 2]
    assert _image(api, doc, blocks[2]).content == _panel(2, 'JPEG')
    assert _image(api, doc, blocks[5]).content == _panel(10)
    hit, = api.get('/api/search', params={'q': '灯光穿过薄雾'}).json()['items']
    assert (hit['doc'], hit['block'], hit['page']) == (doc['id'], blocks[-1]['id'], None)


@pytest.mark.parametrize('compression,trailers', [(1, False), (2, False), (2, True)])
def test_mobi_palmdoc_utf8_and_recindex(api, compression, trailers):
    raw = mobi(compression, trailers=trailers)
    result = _upload(api, 'voyage.mobi', raw)
    assert result.status_code == 200, result.text
    paper = result.json()
    assert (paper['title'], paper['authors'], paper['itemType']) == ('云海航线', '周林', 'book')
    doc, = _detail(api, paper)
    assert doc['pages'] == 0 and api.get(f"/api/docs/{doc['id']}/file").content == raw
    assert [(b['kind'], b['en']) for b in doc['blocks']] == [
        ('heading', '第一章 归航'), ('text', '小船穿过云海。'), ('figure', ''), ('text', 'Go lalalala!'),
    ]
    img = _image(api, doc, doc['blocks'][2])
    assert img.headers['content-type'] == 'image/jpeg' and img.content == _panel(1, 'JPEG')


def _assert_rejected(api, home, name, raw, reason):
    response = _upload(api, name, raw)
    assert response.status_code == 400, response.text
    assert reason in response.json()['detail']
    with Shelf(home).db() as db:
        for table in ('papers', 'docs', 'assets', 'doc_hashes', 'doc_editions'):
            assert not db.execute(f'SELECT 1 FROM {table}').fetchone()


@pytest.mark.parametrize('name,raw,reason', [
    ('locked.epub', epub(**{'META-INF/encryption.xml': '<encryption><EncryptedData/></encryption>'}), '加密'),
    ('locked.mobi', mobi(encryption=2), '加密'),
    ('unsupported.mobi', mobi(compression=17480), 'HUFF'),
    ('broken.mobi', mobi()[:90], 'MOBI'),
    ('broken.epub', b'not an archive', 'EPUB'),
    ('broken.cbz', _zip({'01.png': _panel(1), '02.jpg': b'<script>not a jpeg</script>'}), '图片'),
    ('traversal.cbz', _zip({'../page.png': _panel(1), 'ok.png': _panel(2)}), '路径'),
    ('entities.cbz', _zip({'01.png': _panel(1), 'ComicInfo.xml':
                           '<!DOCTYPE a [<!ENTITY a "abc">]><ComicInfo><Title>&a;</Title></ComicInfo>'}), '实体'),
    ('entities.epub', epub(first='<!DOCTYPE a [<!ENTITY a "abc">]><p>&a;</p>'), '实体'),
    ('invalid_content.epub', epub(first=b'\0\x02\x03'), '正文'),
    ('empty.cbz', _zip({'info.txt': 'Nothing to read.'}), '图片'),
], ids=lambda arg: 'sample' if isinstance(arg, bytes) else str(arg))
def test_invalid_encrypted_and_unsafe_books_are_atomic(api, tmp_path, name, raw, reason):
    _assert_rejected(api, tmp_path, name, raw, reason)


def test_archive_and_xml_limits_apply_before_parsing(api, tmp_path):
    _assert_rejected(api, tmp_path, 'large.cbz', _zip({
        '1.png': _panel(1), 'ComicInfo.xml': '<ComicInfo>' + ' ' * (2 * 1024 * 1024) + '</ComicInfo>',
    }), '过大')
    _assert_rejected(api, tmp_path, 'deep.epub', epub(first='<div>' * 500 + 'text' + '</div>' * 500), '层')
    _assert_rejected(api, tmp_path, 'huge.cbz', _zip({str(n): '' for n in range(5001)}), '过大')


def test_bounded_repeat_reads_and_unsupported_comic_pages(api, tmp_path):
    with ZipFile(io.BytesIO(epub())) as archive:
        opf = archive.read('OEBPS/book.opf').replace(b'<itemref idref="a"/>', b'<itemref idref="a"/>' * 18)
    raw = epub(first='<p>chapter</p>' + ' ' * (1024 * 1024), **{'OEBPS/book.opf': opf})
    _assert_rejected(api, tmp_path, 'repeated.epub', raw, '过大')
    _assert_rejected(api, tmp_path, 'partial.cbz', _zip({'1.png': _panel(1), '2.avif': b'unsupported'}), '图片')


def test_epub_missing_local_image_is_not_a_successful_partial_import(api, tmp_path):
    raw = epub(first='<p>Valid text</p><img src="../Art/missing.jpg"/>')
    _assert_rejected(api, tmp_path, 'incomplete.epub', raw, '图片')


def test_only_local_rasters_survive_comic_svg_and_active_markup(api, tmp_path):
    raw = epub(first='''<html><head><title>Page 1</title></head><body>
        <script>not visible</script><style>not visible</style>
        <iframe src="https://invalid.example/"><img src="../Art/sun%20rise.jpg"/></iframe>
        <img src="file:///tmp/hidden.jpg"/><img src="//invalid.example/one.jpg"/>
        <img src="data:image/svg+xml,ignored"/><img src="../../../../bad.jpg"/>
        <img src="../Art/page.svg"/></body></html>''', **{
            'OEBPS/Art/page.svg': '''<svg xmlns="http://www.w3.org/2000/svg"><script>ignored</script>
                <image href="moon.png"/><image href="sun%20rise.jpg"/></svg>''',
            'OEBPS/Text/01.xhtml': '''<html><head><title>Page 2</title></head><body>
                <svg><image href="../Art/moon.png"/></svg></body></html>''',
        })
    result = _upload(api, 'comic.epub', raw)
    assert result.status_code == 200, result.text
    doc, = _detail(api, result.json())
    assert [(b['kind'], b['en']) for b in doc['blocks']] == [('figure', '')] * 3
    assert [_image(api, doc, b).content for b in doc['blocks']] == [_panel(10), _panel(2, 'JPEG'), _panel(10)]
    with Shelf(tmp_path).db() as db:
        assert db.execute('SELECT count(*) FROM assets').fetchone()[0] == 2


def test_mixed_file_versions_keep_anchors_assets_and_metadata(api):
    paper = _upload(api, 'first.epub', epub()).raise_for_status().json()
    pid = paper['id']
    original, = _detail(api, paper)
    assert _upload(api, 'copy.equb', epub(), pid=pid, part='version').status_code == 409
    result = _upload(api, 'version.mobi', mobi(), pid=pid, part='version', expectedMain=original['id'], label='再版')
    updated = result.raise_for_status().json()
    assert (updated['title'], updated['itemType'], updated['authors']) == ('潮汐手记', 'book', '林雨; 苏晴')
    first, second = _detail(api, updated)
    assert first == original and second['label'] == '再版'
    assert second['blocks'][2]['img'] == first['blocks'][2]['img']
    assert _image(api, second, second['blocks'][2]).content == _panel(1, 'JPEG')
    assert _image(api, first, first['blocks'][2]).content == _panel(2, 'JPEG')
    api.post(f'/api/papers/{pid}/primary', json={'doc': second['id'], 'expected': first['id']}).raise_for_status()
    assert [d['id'] for d in _detail(api, updated)] == [second['id'], first['id']]
    api.delete(f'/api/papers/{pid}').raise_for_status()
    assert api.get(f"/api/docs/{first['id']}/image/{first['blocks'][2]['img']}").status_code == 404


def test_non_linear_spine_items_are_not_repeated_in_main_text(api):
    with ZipFile(io.BytesIO(epub())) as archive:
        opf = archive.read('OEBPS/book.opf').replace(
            b'</spine>', b'<itemref idref="a" linear="no"/></spine>')
    raw = epub(**{'OEBPS/book.opf': opf})
    result = _upload(api, 'linear.epub', raw).raise_for_status().json()
    doc, = _detail(api, result)
    assert [b['en'] for b in doc['blocks'] if b['kind'] == 'heading'] == ['第一章 潮声', '第二章 灯塔']


def test_invalid_record_offsets_and_compressed_distances(api, tmp_path):
    raw = bytearray(mobi())
    offset, = struct.unpack_from('>I', raw, 86)
    raw[offset:offset + 2] = b'\x80\x0f'  # back-reference before any text
    _assert_rejected(api, tmp_path, 'corrupt.mobi', bytes(raw), 'MOBI')
    struct.pack_into('>I', raw, 86, 0)
    _assert_rejected(api, tmp_path, 'overlap.mobi', bytes(raw), 'MOBI')


def test_broken_recindex_does_not_silently_drop_illustrations(api, tmp_path):
    raw = mobi(1).replace(b'recindex="00001"', b'recindex="00999"')
    _assert_rejected(api, tmp_path, 'missing.mobi', raw, '图片')


def test_capped_images_and_checked_mime_not_extensions(api, tmp_path):
    out = io.BytesIO()
    Image.new('L', (33000, 1)).save(out, 'PNG')
    _assert_rejected(api, tmp_path, 'wide.cbz', _zip({'a.png': out.getvalue()}), '像素')
    raw = _zip({'1.jpg': _panel(2), '2.png': _panel(1, 'JPEG'), '__MACOSX/._p1.png': b'ignored'})
    paper = _upload(api, 'No metadata.cbz', raw).raise_for_status().json()
    assert paper['title'] == 'No metadata'
    doc, = _detail(api, paper)
    assert [_image(api, doc, b).headers['content-type'] for b in doc['blocks']] == ['image/png', 'image/jpeg']


def test_pdb_title_fallback_and_exth_title_precedence(api):
    raw = bytearray(mobi())
    head, = struct.unpack_from('>I', raw, 78)
    struct.pack_into('>II', raw, head + 84, 0, 0)
    paper = _upload(api, 'different.mobi', bytes(raw)).raise_for_status().json()
    assert paper['title'] == 'Sky!' and paper['authors'] == '周林'
    struct.pack_into('>I', raw, head + 16 + 232 + 12, 503)
    paper = _upload(api, 'second.mobi', bytes(raw)).raise_for_status().json()
    assert paper['title'] == '周林' and not paper['authors']


def test_xml_depth_is_bounded_even_for_ignored_metadata(api, tmp_path):
    raw = _zip({'1.png': _panel(1), 'ComicInfo.xml': '<ComicInfo>' + '<x>' * 300 + '</x>' * 300 + '</ComicInfo>'})
    _assert_rejected(api, tmp_path, 'nested.cbz', raw, '层')


def test_synthetic_book_bytes_are_reproducible():
    for sample in (cbz, epub, mobi):
        assert sample() == sample()


@pytest.mark.parametrize('fmt', ['epub', 'mobi'])
def test_short_chapter_paragraphs_not_prose_or_contents_links(api, fmt):
    body = '''<p><a href="#c1">第一回：灯下读书</a></p>
        <p id="c1">第一回：灯下读书</p><p>第一回见到你。</p>
        <p>他们再次相逢。 第九十回：信使归来，云开雾散</p>
        <p>第一二○回：重返海岛</p><p>第一百二十回：告别</p>
        <p>第12章 夜雨</p><p>第一章：这是一句普通的叙述。</p>
        <p><a filepos="42">CHAPTER II.</a></p><p>CHAPTER II.<br/>The Bay</p>
        <p>Chapter I was short.</p><p>第二回：''' + '长' * 100 + '</p>'
    raw = epub(first=body, **{'OEBPS/Text/01.xhtml': '<p>尾声。</p>'}) if fmt == 'epub' else mobi(body=body)
    paper = _upload(api, 'chapters.' + fmt, raw).raise_for_status().json()
    doc, = _detail(api, paper)
    assert [b['en'] for b in doc['blocks'] if b['kind'] == 'heading' and b['level'] == 1] == [
        '第一回：灯下读书', '第九十回：信使归来，云开雾散', '第一二○回：重返海岛',
        '第一百二十回：告别', '第12章 夜雨', 'CHAPTER II.',
    ]
    assert any(b['en'] == '他们再次相逢。' and b['kind'] == 'text' for b in doc['blocks'])
