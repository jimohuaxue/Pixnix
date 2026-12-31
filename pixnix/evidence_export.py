"""Build an offline comparison and a separate, auditable source register."""
from collections import defaultdict
from io import BytesIO

from fastapi import HTTPException, Response
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, Field


class Comparison(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=1000)
    cards: dict[str, int] = Field(max_length=5000)
    metrics: list[str] = Field(min_length=1, max_length=100)


def _sheet(book, name, headers, widths):
    ws = book.create_sheet(name)
    ws.freeze_panes = 'B2'
    ws.sheet_view.showGridLines = False
    for i, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = width
    _row(ws, 1, headers)
    return ws


def _row(ws, index, values):
    lines = 1
    for i, text in enumerate(values, 1):
        cell = ws.cell(index, i)
        if text:
            if len(text) > 32767:
                raise ValueError('同一单元格内容过长，请缩小筛选范围。')
            cell.value = ILLEGAL_CHARACTERS_RE.sub('', text)
            cell.data_type = 's'  # Even an excerpt starting with '=' is never executable.
            lines = max(lines, text.count('\n') + 1)
        cell.alignment = Alignment(wrap_text=True, vertical='center')
        if index == 1:
            cell.fill = PatternFill('solid', fgColor='25496A')
            cell.font = Font(color='FFFFFF', bold=True)
        elif index % 2 == 0:
            cell.fill = PatternFill('solid', fgColor='EEF5FC')
    ws.row_dimensions[index].height = 27 if index == 1 else min(360, max(56, 19 * (lines + 1)))


def workbook(item, papers, cards, base):
    metrics = item.metrics
    if (len(set(metrics)) != len(metrics) or len(set(item.ids)) != len(item.ids)
            or any(not k.strip() or len(k) > 80 for k in metrics)):
        raise ValueError('请核对所选论文和指标。')
    by_id = {p['id']: p for p in papers}
    if not set(item.ids) <= by_id.keys():
        raise HTTPException(409, '所选文献已变化，请重新打开对比表。')
    selected = [c for c in cards if c['id'] in item.cards]
    if len(selected) != len(item.cards) or any(
        c['pid'] not in item.ids or c['metric'] not in metrics or c['rev'] != item.cards[c['id']]
        for c in selected
    ):
        raise HTTPException(409, '证据卡已变更，请重新打开对比表。')
    book = Workbook()
    book.remove(book.active)
    matrix = _sheet(book, '论文对比', ['文献', *metrics], [52, *[32 for _ in metrics]])
    details = _sheet(book, '证据明细', [
        '编号', '文献', '指标 / 主题', '数值或结论', '研究方式', '条件', '原文摘录 / 选区', '笔记',
        '附件版本', '位置', 'DOI', '回到原文', '附件 ID', '选区坐标', '引用键',
    ], [10, 44, 22, 30, 14, 30, 70, 42, 32, 20, 33, 18, 36, 42, 25])
    cells = defaultdict(list)
    for n, c in enumerate(selected, 1):
        p = by_id[c['pid']]
        doc = next(d for d in p['docs'] if d['id'] == c['doc'])
        label = doc['label'] or doc['filename'] or doc['part']
        location = f"PDF 第 {c['page']} 页" if c['page'] else f"{c['block']} · {c['side']}"
        number = f'E{n}'
        summary = ' · '.join(x for x in [c['method'], c['condition'], number] if x)
        cells[c['pid'], c['metric']].append(f"{c['value']} [{summary}]" if c['value'] else f'[{summary}]')
        _row(details, n+1, [number, p['title'], c['metric'], c['value'], c['method'], c['condition'],
                             c['quote'] or '框选图像', c['note'], label, location, p['doi'], '回到原文',
                             c['doc'], str(c['region']) if c['region'] else '', p['citeKey']])
        link = details.cell(n+1, 12)
        link.hyperlink = f"{base}#/evidence/{c['id']}"
        link.font = Font(color='1665B1', underline='single')
    for index, pid in enumerate(item.ids, 2):
        _row(matrix, index, [by_id[pid]['title'], *['\n'.join(cells.get((pid, k), [])) for k in metrics]])
    for sheet in book:
        sheet.auto_filter.ref = sheet.dimensions
    output = BytesIO()
    book.save(output)
    return Response(output.getvalue(),
                    media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': 'attachment; filename="pixnix-evidence.xlsx"'})
