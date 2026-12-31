"""Per-paper overrides only. Journal reference data never overwrites the user's metadata."""
import base64
import re
import uuid
from io import BytesIO
from typing import Literal

from fastapi import HTTPException
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field

from .journal_catalog import key

MAX_BYTES = 5 * 1024 * 1024


class CoverEdit(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['remove', 'journal', 'issue']
    expected: str = Field(max_length=32)
    image: str = Field('', max_length=4 * ((MAX_BYTES + 2) // 3))


def validate(old, paper, edit):
    prev = old or {}
    factor, year = paper['impactFactor'], paper['impactYear']
    changed = prev.get('journal') and (key(prev['journal']) != key(paper['journal']) or
                                        prev['itemType'] != paper['itemType'])
    if changed and factor and prev.get('impactFactor') == factor and prev.get('impactYear') == year:
        raise HTTPException(409, '期刊已变化，请先清空旧 IF 和来源，或填写新期刊的数据。')
    # Unrelated edits must still work with non-standard fields from older releases.
    if any(paper[k] != prev.get(k, '') for k in ('impactFactor', 'impactYear', 'impactSource')):
        if factor and not re.fullmatch(r'(?:<\s*)?[0-9]{1,4}(?:\.[0-9]{1,4})?', factor):
            raise ValueError('IF 请填写非负数，例如 3.4；极小值可填 <0.1。')
        if year and not re.fullmatch(r'(?:19|20)[0-9]{2}', year):
            raise ValueError('IF 统计年份请填写四位年份。')
        if not factor and (year or paper['impactSource']):
            raise ValueError('请填写 IF，或同时清空统计年份和来源。')
    if edit is not None:
        change = CoverEdit.model_validate(edit)
        if change.expected != prev.get('coverId', ''):
            raise HTTPException(409, '封面已变化，请刷新后重新编辑。')
        if change.kind != 'remove':
            if paper['itemType'] != 'journal' or not paper['journal']:
                raise ValueError('请先填写期刊名称，并选择期刊论文。')
            if change.kind == 'issue' and not (paper['volume'] and paper['issue']):
                raise ValueError('当期封面需要同时填写卷次和期刊号。')
        return
    if prev.get('coverId'):
        keys = ['itemType', 'journal']
        if prev['coverKind'] == 'issue':
            keys.extend(['year', 'volume', 'issue'])
        if any(paper[k] != prev.get(k, '') for k in keys):
            raise HTTPException(409, '期刊或卷期已变化，请移除或重新选择对应封面。')


def _thumbnail(encoded):
    try:
        raw = base64.b64decode(encoded, validate=True)
        if not raw or len(raw) > MAX_BYTES:
            raise ValueError
        with Image.open(BytesIO(raw), formats=('JPEG', 'PNG', 'WEBP')) as img:
            if img.width * img.height > 12_000_000 or getattr(img, 'is_animated', False):
                raise ValueError
            img.thumbnail((480, 640), Image.Resampling.LANCZOS)
            rgba = ImageOps.exif_transpose(img).convert('RGBA')
            flat = Image.new('RGB', rgba.size, 'white')
            flat.paste(rgba, mask=rgba.getchannel('A'))
            out = BytesIO()
            flat.save(out, format='JPEG', quality=88, optimize=True)
            return out.getvalue()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError('请选择有效的静态 JPG、PNG 或 WebP 封面（限 5 MB、1200 万像素）。') from exc


def save_cover(db, pid, edit):
    if edit['kind'] == 'remove':
        db.execute('DELETE FROM paper_covers WHERE pid=?', (pid,))
    else:
        db.execute('''INSERT INTO paper_covers(pid,id,kind,image) VALUES(?,?,?,?)
            ON CONFLICT(pid) DO UPDATE SET id=excluded.id,kind=excluded.kind,image=excluded.image''',
                   (pid, uuid.uuid4().hex, edit['kind'], _thumbnail(edit.get('image', ''))))
