"""Offline book import. Archive members are data, never filesystem paths."""

import io
import posixpath
import re
import struct
import xml.etree.ElementTree as ET
import zlib
from collections import Counter
from html.parser import HTMLParser
from itertools import pairwise
from pathlib import Path
from struct import unpack_from
from types import SimpleNamespace
from urllib.parse import unquote
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from PIL import Image, ImageOps

SUFFIXES = ('.cbz', '.epub', '.equb', '.mobi')
_MIB = 1024 * 1024
_MAX_TEXT = 16 * _MIB
MAX_IMAGE = 20 * _MIB
_MAX_PIXELS = 32_000_000
_IMAGE_TYPES = {'JPEG': 'jpg', 'PNG': 'png', 'GIF': 'gif', 'WEBP': 'webp'}
# Include common unsupported page formats so a mixed comic fails explicitly
# rather than appearing to import successfully with pages missing.
_IMAGE_EXTENSIONS = ('.jpg', '.jpeg', '.jfif', '.png', '.gif', '.webp', '.avif', '.bmp', '.tif',
                     '.tiff', '.jxl', '.heic', '.svg')


def _check_image(image, previous_pixels=0):
    width, height = image.size
    pixels = width * height
    if pixels > _MAX_PIXELS or max(width, height) > 32768 or previous_pixels + pixels > 2_000_000_000:
        raise ValueError('电子书图片像素过多。')
    if getattr(image, 'is_animated', False):
        raise ValueError('电子书暂不支持动画图片。')


class _Book:
    def __init__(self):
        self.title = self.authors = self.publisher = self.date = ''
        self.cover_offset = 0
        self.blocks = []
        self.counts = Counter()
        self.images = {}
        self.figures = {}
        self.pixels = 0

    def add(self, kind, text, **fields):
        n = len(self.blocks) + 1
        if n > 100_000:
            raise ValueError('电子书段落过多。')
        self.counts[kind] += 1
        prefix = {'heading': 'H', 'text': 'P', 'figure': 'Fig.'}[kind]
        label = f'{prefix}{self.counts[kind]}'
        self.blocks.append(dict(id=f'b-{n}', kind=kind, en=text, zh='', label=label, **fields))

    def image(self, key, read, alt=''):
        if self.counts['figure'] >= 2000:
            raise ValueError('电子书图片过多。')
        if key not in self.figures:
            data = read(key, MAX_IMAGE)
            try:
                with Image.open(io.BytesIO(data), formats=tuple(_IMAGE_TYPES)) as image:
                    _check_image(image, self.pixels)
                    width, height = image.size
                    self.pixels += width * height
                    image.load()
                    name = f'img-{len(self.images) + 1}.{_IMAGE_TYPES[image.format]}'
            except (OSError, Image.DecompressionBombError, SyntaxError):
                raise ValueError('电子书图片损坏或格式不支持，请使用 JPEG、PNG、GIF 或 WebP。') from None
            self.images[name] = data
            self.figures[key] = {'img': name, 'width': width, 'height': height}
        self.add('figure', alt, **self.figures[key])


class _Archive:
    """Validate before inflation; also bound re-reads of repeated spine entries."""

    def __init__(self, archive):
        self.archive = archive
        self.names = set()
        self.remaining = _MAX_TEXT
        if len(archive.filelist) > 5000 or sum(i.file_size for i in archive.filelist) > 200 * _MIB:
            raise ValueError('电子书解压后过大。')
        for info in archive.infolist():
            name = info.orig_filename
            if info.flag_bits & 1:
                raise ValueError('不支持加密的电子书压缩包。')
            if info.compress_type not in (ZIP_STORED, ZIP_DEFLATED):
                raise ValueError('电子书压缩方式不支持。')
            if (len(name) > 1024 or name.startswith('/') or '..' in name.split('/')
                    or any(c in name for c in (':', '\\', '\0')) or name in self.names):
                raise ValueError('电子书内含不安全或重复的路径。')
            self.names.add(name)

    def read(self, name, limit):
        info = self.archive.getinfo(name)
        if info.file_size > limit:
            raise ValueError('电子书内容解压后过大。')
        with self.archive.open(info) as member:
            data = member.read(info.file_size + 1)
        if len(data) != info.file_size:
            raise ValueError('电子书内容不完整。')
        return data

    def markup(self, name, limit=_MAX_TEXT):
        data = self.read(name, min(limit, self.remaining))
        self.remaining -= len(data)
        encoding = 'utf-16' if data.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
        text = data.decode(encoding)
        if '\0' in text:
            raise ValueError('电子书正文损坏或编码不支持。')
        if re.search(r'<!\s*ENTITY\b', text, re.IGNORECASE) or re.search(r'<!DOCTYPE[^<>]*\[', text, re.IGNORECASE):
            raise ValueError('不支持含实体声明的电子书 XML。')
        return text

    def xml(self, name):
        text = self.markup(name, 2 * _MIB)
        if text.count('<') > 50_000:
            raise ValueError('电子书 XML 节点过多。')
        events = ET.iterparse(io.StringIO(text), events=('start', 'end'))
        depth = 0
        for event, _ in events:
            depth += 1 if event == 'start' else -1
            if depth > 128:
                raise ValueError('电子书 XML 嵌套层数过多。')
        return events.root


def _clean(text):
    return ' '.join(text.split())


# Some editions flatten both chapter headings and the preceding paragraph into
# one <p>. Only split a short, distinctly numbered title at a sentence boundary.
_CHAPTER = re.compile(
    r'(?:^|(?<=[。！？] ))第 ?[\d〇○零一二三四五六七八九十百千万兩两]{1,10} ?[章回卷部]'
    r'(?:[ ：:—-][^。！？；;]{0,64})?$|^chapter (?:[ivxlcdm]{1,12}|\d{1,6})\.?$',
    re.IGNORECASE,
)


class _Text(HTMLParser):
    """Stream plain text and image events in order; never pass markup to the reader."""

    _skip = ('head', 'title', 'style', 'script', 'noscript', 'template', 'iframe', 'object', 'audio', 'video')
    _breaks = ('p', 'div', 'li', 'dd', 'dt', 'br', 'hr', 'pre', 'blockquote', 'section', 'article',
               'figure', 'figcaption', 'tr', 'td', 'th', 'mbp:pagebreak')
    _headings = ('h1', 'h2', 'h3', 'h4', 'h5', 'h6')
    _void = ('area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta',
             'param', 'source', 'track', 'wbr', 'mbp:pagebreak')

    def __init__(self, book, image):
        super().__init__()
        self.book = book
        self.image = image
        self.buffer = []
        self.level = 0
        self.skip = ''
        self.depth = 0
        self.linked = False

    def flush(self):
        text = _clean(''.join(self.buffer))
        self.buffer.clear()
        if text and self.level:
            self.book.add('heading', text, level=self.level)
        elif not self.linked and (chapter := _CHAPTER.search(text)):
            if chapter.start():
                self.book.add('text', text[:chapter.start()].rstrip())
            self.book.add('heading', chapter[0], level=1)
        elif text:
            self.book.add('text', text)
        self.linked = False

    def handle_starttag(self, tag, attrs):
        tag = tag.removeprefix('xhtml:')
        if tag not in self._void:
            self.depth += 1
            if self.depth > 256:
                raise ValueError('电子书正文嵌套层数过多。')
        if self.skip:
            return
        if tag in self._skip:
            self.skip = tag
        elif tag == 'a' and any(k in ('href', 'filepos') for k, _ in attrs):
            self.linked = True  # Don't duplicate the table of contents in navigation.
        elif tag in self._headings:
            self.flush()
            self.level = int(tag[1])
        elif tag in self._breaks:
            self.flush()
        elif tag in ('img', 'image', 'svg:image'):
            self.flush()
            self.image(dict(attrs))

    def handle_endtag(self, tag):
        tag = tag.removeprefix('xhtml:')
        if tag not in self._void:
            self.depth = max(0, self.depth - 1)
        if self.skip:
            if tag == self.skip:
                self.skip = ''
        elif tag in self._headings or tag in self._breaks:
            self.flush()
            self.level = 0

    def handle_data(self, data):
        if not self.skip:
            self.buffer.append(data)

    def parse(self, text):
        self.feed(text)
        self.close()
        self.flush()


def _relative(base, ref):
    # URI resolution is confined to the archive, including after percent decoding.
    ref = unquote(re.split('[?#]', ref, 1)[0]).strip()
    if not ref or ref.startswith('/') or any(c in ref for c in (':', '\\', '\0')):
        return ''
    path = posixpath.normpath(posixpath.join(posixpath.dirname(base), ref))
    return '' if path == '..' or path.startswith('../') else path


def _epub_package(archive):
    if 'META-INF/encryption.xml' in archive.names:
        raise ValueError('不支持加密或带 DRM 的 EPUB。')
    container = archive.xml('META-INF/container.xml')
    root = container.find('.//{*}rootfile')
    if root is None:
        raise ValueError('EPUB 缺少根文件。')
    opf = _relative('', root.get('full-path', ''))
    return opf, archive.xml(opf)


def _epub_cover(archive):
    opf, package = _epub_package(archive)
    ids = {meta.get('content', '').strip() for meta in package.findall('{*}metadata/{*}meta')
           if meta.get('name', '').strip().lower() == 'cover'} - {''}
    cover = ''
    for item in package.findall('{*}manifest/{*}item'):
        declared = 'cover-image' in item.get('properties', '').split()
        if not declared and item.get('id') not in ids:
            continue
        name = _relative(opf, item.get('href', ''))
        if name in archive.names:
            cover = name
            if declared:
                break
    if not cover:
        guide = package.find('{*}guide/{*}reference[@type="cover"]')
        if guide is None:
            return None
        cover = _relative(opf, guide.get('href', ''))
    if not cover or cover not in archive.names:
        return None
    # A guide may name a page. Follow one local image reference, never render XML.
    if cover.lower().endswith(('.xhtml', '.html', '.htm', '.svg')):
        for element in archive.xml(cover).iter():
            if element.tag.rsplit('}', 1)[-1] in ('img', 'image'):
                ref = element.get('src') or element.get('href') or element.get('{http://www.w3.org/1999/xlink}href', '')
                name = _relative(cover, ref)
                if name in archive.names:
                    return archive.read(name, MAX_IMAGE)
        return None
    return archive.read(cover, MAX_IMAGE)


def _epub(book, archive):
    opf, package = _epub_package(archive)
    metadata = package.find('{*}metadata')
    if metadata is not None:
        book.title = _clean(metadata.findtext('{*}title') or '')
        book.authors = '; '.join(_clean(e.text) for e in metadata.findall('{*}creator') if e.text)
        book.publisher = _clean(metadata.findtext('{*}publisher') or '')
        book.date = metadata.findtext('{*}date') or ''
    manifest = {item.get('id'): (_relative(opf, item.get('href', '')), item.get('media-type', ''))
                for item in package.findall('{*}manifest/{*}item')}

    def read_chapter(chapter, *, svg=False):
        def image(attrs):
            ref = attrs.get('src') or attrs.get('xlink:href') or attrs.get('href') or ''
            key = _relative(chapter, ref)
            if not key:
                return
            if key not in archive.names:
                raise ValueError('EPUB 缺少正文引用的本地图片。')
            # Only follow the raster references inside one level of SVG wrappers.
            # Never store the SVG itself as an asset or follow nested SVG links.
            if key.lower().endswith('.svg'):
                if not svg:
                    read_chapter(key, svg=True)
            else:
                book.image(key, archive.read, _clean(attrs.get('alt') or ''))

        _Text(book, image).parse(archive.markup(chapter))

    for entry in package.findall('{*}spine/{*}itemref'):
        if entry.get('linear') == 'no':
            continue
        chapter, mime = manifest[entry.get('idref')]
        if mime.startswith('image/') and mime != 'image/svg+xml':
            book.image(chapter, archive.read)
        elif mime in ('application/xhtml+xml', 'text/html', 'image/svg+xml', ''):
            read_chapter(chapter, svg=mime == 'image/svg+xml')
        else:
            raise ValueError('EPUB 含不支持的正文格式。')


def _natural_key(name):
    parts = [int(part) if part.isdecimal() else part for part in re.split(r'(\d+)', name.casefold())]
    return parts, name


def _cbz(book, archive):
    for name in sorted(archive.names, key=_natural_key):
        if any(part.startswith('.') or part == '__MACOSX' for part in name.split('/')):
            continue
        if name.lower().endswith(_IMAGE_EXTENSIONS):
            book.image(name, archive.read)
        elif name.rsplit('/', 1)[-1].lower() == 'comicinfo.xml':
            meta = archive.xml(name)
            book.title = meta.findtext('Title', '').strip()
            book.authors = meta.findtext('Writer', '').strip()


def _palmdoc(data, limit):
    """Expand a single PalmDOC record. Back-references may overlap the output."""
    out = bytearray()
    i = 0
    while i < len(data):
        code = data[i]
        i += 1
        if 1 <= code <= 8:
            if i + code > len(data):
                raise ValueError('MOBI 文字记录不完整。')
            out.extend(data[i:i + code])
            i += code
        elif code < 128:
            out.append(code)
        elif code < 192:
            if i == len(data):
                raise ValueError('MOBI 压缩记录不完整。')
            pair = ((code & 63) << 8) | data[i]
            i += 1
            distance = pair >> 3
            if not 0 < distance <= len(out):
                raise ValueError('MOBI 压缩记录损坏。')
            for _ in range((pair & 7) + 3):
                out.append(out[-distance])
        else:
            out.extend((32, code ^ 128))
        if len(out) > limit:
            raise ValueError('MOBI 解压后过大。')
    return out


def _strip_trailers(data, flags):
    # Optional index entries end in reverse variable-width lengths; bit 0 is
    # different: UTF-8 overlap bytes duplicated in the next text record.
    end = len(data)
    for _ in range((flags >> 1).bit_count()):
        size = 0
        for i in range(min(4, end)):
            c = data[end - 1 - i]
            size |= (c & 127) << (7 * i)
            if c & 128:
                break
        else:
            raise ValueError('MOBI 记录尾部损坏。')
        if not i < size <= end:
            raise ValueError('MOBI 记录长度错误。')
        end -= size
    if flags & 1:
        if end == 0:
            raise ValueError('MOBI 缺少字符边界信息。')
        end -= (data[end - 1] & 3) + 1
        if end < 0:
            raise ValueError('MOBI 字符边界错误。')
    return data[:end]


def _mobi_metadata(book, head, header_end, encoding):
    start, size = unpack_from('>II', head, 84)
    if start + size <= len(head):
        book.title = _clean(head[start:start + size].decode(encoding).strip('\0'))
    if header_end < 132 or not unpack_from('>I', head, 128)[0] & 0x40:
        return
    marker, length, count = unpack_from('>4sII', head, header_end)
    end = header_end + length
    if marker != b'EXTH' or end > len(head) or count > 4096:
        raise ValueError('MOBI 扩展信息损坏。')
    pos = header_end + 12
    authors = []
    for _ in range(count):
        kind, length = unpack_from('>II', head, pos)
        if length < 8 or pos + length > end:
            raise ValueError('MOBI 扩展记录长度错误。')
        if kind == 201 and length == 12:
            book.cover_offset, = unpack_from('>I', head, pos + 8)
        if kind in (100, 101, 106, 503):
            value = _clean(head[pos + 8:pos + length].decode(encoding).strip('\0'))
            if kind == 100:
                authors.append(value)
            elif kind == 101:
                book.publisher = value
            elif kind == 106:
                book.date = value
            elif value:
                book.title = value
        pos += length
    book.authors = '; '.join(authors)


def _mobi(book, raw, *, cover_only=False):
    if len(raw) < 78 or raw[60:68] != b'BOOKMOBI':
        raise ValueError('不是有效的 MOBI 电子书。')
    count, = unpack_from('>H', raw[76:78])
    if count < 2 or 78 + 8 * count > len(raw):
        raise ValueError('MOBI 记录表损坏。')
    table = raw[78:78 + 8 * count]
    offsets = [unpack_from('>I', table, 8 * i)[0] for i in range(count)] + [len(raw)]
    if offsets[0] < 78 + 8 * count or any(a > b for a, b in pairwise(offsets)):
        raise ValueError('MOBI 记录位置错误。')

    def record(index, limit):
        if offsets[index + 1] - offsets[index] > limit:
            raise ValueError('MOBI 记录过大。')
        return raw[offsets[index]:offsets[index + 1]]

    # All MOBI field offsets below include the 16-byte PalmDOC header.
    head = record(0, 2 * _MIB)
    if len(head) < 112 or head[16:20] != b'MOBI':
        raise ValueError('MOBI 文件头损坏。')
    compression, size, ntext, record_size, encryption = unpack_from('>H2xIHHH', head)
    length, codepage, version = unpack_from('>I4xI4xI', head, 20)
    header_end = 16 + length
    if encryption or (header_end >= 176 and unpack_from('>I', head, 172)[0] not in (0, 0xffffffff)):
        raise ValueError('不支持加密或带 DRM 的 MOBI。')
    if compression not in (1, 2) or version >= 8:
        raise ValueError('仅支持未加密的传统 MOBI（无压缩或 PalmDOC 压缩），不支持 HUFF/CDIC 或 KF8。')
    if not 112 <= header_end <= len(head) or not 0 < ntext < count or not 0 < size <= _MAX_TEXT:
        raise ValueError('MOBI 文件头或文字长度无效。')
    encoding = {65001: 'utf-8', 1252: 'cp1252'}.get(codepage)
    if not encoding:
        raise ValueError('仅支持 UTF-8 或 Windows-1252 编码的 MOBI。')
    _mobi_metadata(book, head, header_end, encoding)
    first, = unpack_from('>I', head, 108)
    if cover_only:
        # EXTH 201 is relative to the first image, not a text recindex.
        if ntext < first < count:
            index = first + book.cover_offset
            return record(index if index < count else first, MAX_IMAGE)
        return None
    if not book.title:
        book.title = _clean(raw[:32].split(b'\0', 1)[0].decode(encoding, errors='ignore'))
    flags = unpack_from('>H', head, 242)[0] if header_end >= 244 else 0
    text = bytearray()
    for i in range(1, ntext + 1):
        data = _strip_trailers(record(i, _MIB), flags)
        limit = min(record_size or 4096, _MAX_TEXT - len(text))
        if compression == 2:
            data = _palmdoc(data, limit)
        if len(data) > limit:
            raise ValueError('MOBI 文字记录过长。')
        text.extend(data)
    if len(text) < size:
        raise ValueError('MOBI 正文不完整。')

    def image(attrs):
        if 'recindex' not in attrs:
            return
        ref = (attrs.get('recindex') or '').strip()
        if not re.fullmatch(r'[0-9]{1,10}', ref):
            raise ValueError('MOBI 图片编号无效。')
        index = first + int(ref) - 1
        if not ntext < first <= index < count:
            raise ValueError('MOBI 缺少对应的图片记录。')
        book.image(index, record, _clean(attrs.get('alt') or ''))

    _Text(book, image).parse(text[:size].decode(encoding))


def _thumbnail(data):
    if not data or len(data) > MAX_IMAGE:
        return None
    with Image.open(io.BytesIO(data), formats=tuple(_IMAGE_TYPES)) as image:
        _check_image(image)
        image.thumbnail((320, 320), Image.Resampling.LANCZOS)
        rgba = ImageOps.exif_transpose(image).convert('RGBA')
        flat = Image.new('RGB', rgba.size, 'white')
        flat.paste(rgba, mask=rgba.getchannel('A'))
        out = io.BytesIO()
        flat.save(out, 'JPEG', quality=85)
        return out.getvalue()


def book_cover(raw, suffix=None):
    """Best-effort preview from an original book BLOB or a saved raster asset."""
    try:
        if suffix is None:
            return _thumbnail(raw)
        if suffix == '.mobi':
            return _thumbnail(_mobi(_Book(), raw, cover_only=True))
        # sqlite3.Blob supports random access but lacks ZipFile's seekable() method.
        # Read only the package and cover, not the spine or the entire original BLOB.
        source = SimpleNamespace(read=raw.read, seek=raw.seek, tell=raw.tell, seekable=lambda: True)
        with ZipFile(source) as archive:
            return _thumbnail(_epub_cover(_Archive(archive)))
    except (BadZipFile, zlib.error, struct.error, OSError, ValueError, LookupError,
            SyntaxError, RuntimeError, EOFError, OverflowError, Image.DecompressionBombError):
        # Optional metadata and out-of-spine images weren't validated on import.
        return None


def extract_book(raw, filename):
    from .discovery import normalize_date

    book = _Book()
    suffix = Path(filename).suffix.lower()
    try:
        if suffix == '.mobi':
            _mobi(book, raw)
        else:
            parse = _cbz if suffix == '.cbz' else _epub
            with ZipFile(io.BytesIO(raw)) as archive:
                parse(book, _Archive(archive))
    except (BadZipFile, KeyError, ET.ParseError, UnicodeError):
        fmt = {'.cbz': 'CBZ', '.mobi': 'MOBI'}.get(suffix, 'EPUB')
        raise ValueError(f'{fmt} 文件损坏、缺少内容或编码不支持。') from None
    if not book.blocks:
        raise ValueError('电子书中没有可阅读的文字或图片。')
    return {
        'title': book.title or Path(filename).stem, 'authors': book.authors, 'itemType': 'book',
        'publisher': book.publisher, 'published': normalize_date(book.date.strip()),
        'blocks': book.blocks, 'pages': 0, 'images': book.images,
    }
