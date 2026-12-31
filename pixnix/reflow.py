"""Non-destructive PDF views. Cache geometry only, never model output or page pixels."""
import json
import re
from functools import lru_cache

from fastapi import HTTPException, Response

from .files import parser_lock


def routes(app, shelf):
    def document(db, did, columns):
        row = db.execute(f'SELECT {columns} FROM active_docs WHERE id=? AND lower(filename) LIKE ?',
                         (did, '%.pdf')).fetchone()
        if not row:
            raise HTTPException(404, '找不到 PDF 附件')
        return row

    @lru_cache(maxsize=12)
    def geometry(did):
        from .layout import analyze

        with shelf.db() as db:
            doc = document(db, did, 'raw,blocks,part,pid')
            if doc['part'] != 'revision':
                return analyze(doc['raw'], json.loads(doc['blocks']))
            original = db.execute("SELECT id FROM docs WHERE pid=? AND part='main'", (doc['pid'],)).fetchone()
        # A revised edition has its own text, annotations and reading position.
        # Coordinates still refer to the original PDF, never to the rewritten text.
        source = geometry(original[0])
        blocks = json.loads(doc['blocks'])
        order = [b['id'] for b in blocks]
        anchors = source.get('anchors', {})
        figures = [{**fig, 'labels': []} for fig in source['figures'] if fig['block'] in order]
        equations = []
        for b in blocks:
            for match in re.finditer(r'\$\$(.+?)\$\$', b['en'], re.DOTALL):
                tag = re.search(r'\\tag\{([^{}]+)\}', match[1])
                if not tag:
                    continue
                eq = next((e for e in source['equations'] if e['number'] == tag[1]
                           and e['page'] == b.get('page')), None)
                if eq:
                    equations.append({**eq, 'block': b['id'], 'blocks': [],
                                      'parts': [{'block': b['id'], 'text': match[0]}]})
        return {'order': order, 'figures': figures, 'equations': equations,
                'anchors': {k: anchors[k] for k in order if k in anchors and not k.startswith('ref-')}}

    @app.get('/api/docs/{did}/layout')
    def plan(did: str):
        # Attachments are immutable. Check existence even on a cache hit after deletion.
        with shelf.db() as db:
            document(db, did, 'id')
        with parser_lock:
            return geometry(did)

    @app.get('/api/docs/{did}/crop/{kind}/{index}')
    def preview(did: str, kind: str, index: int):
        if kind not in ('figure', 'equation') or index < 0:
            raise HTTPException(404, '无效的图文区域')
        items = plan(did)[kind+'s']
        if index >= len(items):
            raise HTTPException(404, '未找到对应区域')
        with shelf.db() as db:
            raw = document(db, did, 'raw')['raw']
        from .layout import render_crop

        item = items[index]
        with parser_lock:
            png = render_crop(raw, item['page'], item['region'])
        return Response(png, media_type='image/png')

    return plan
