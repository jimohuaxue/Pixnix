"""Explore the graph through the compiled app, not a canned network."""
from playwright.sync_api import expect

from tests.test_browser import browser_page  # noqa: F401


def library(p):
    root = p.url.split('#')[0]+'api/'
    headers = {'X-Pixnix': '1'}
    items = []
    for n, title in enumerate(['Feedback control of resonant networks', 'Feedback control in optical networks',
                               'Diffraction at apertures', 'Forest conservation'], 1):
        r = p.request.post(root+'papers', headers=headers, data={
            'title': title, 'doi': f'10.1234/atlas{n}', 'year': str(2010+n)})
        assert r.ok
        items.append(r.json())
    data = ('# Programmable systems\n\nWe compare feedback control with feedforward control [1–2].\n\n'
            'A grating can produce diffraction [3].\n\n## References\n\n'
            '[1] Alpha. doi:10.1234/atlas1\n\n[2] Beta. doi:10.1234/atlas2\n\n[3] Gamma. doi:10.1234/atlas3')
    article = p.request.post(root+'files', headers=headers, multipart={'file': {
        'name': 'control.md', 'mimeType': 'text/markdown', 'buffer': data.encode()}})
    assert article.ok
    p.reload()
    return [x['id'] for x in items] + [article.json()['id']]


def test_network_provenance_navigation_and_camera(request):
    p = request.getfixturevalue('browser_page')
    a, b, c, isolated, source = library(p)
    calls = []
    p.on('request', lambda req: calls.append(req.url) if req.method != 'GET' else None)
    p.get_by_role('button', name='论文地图', exact=True).click(timeout=1800)
    d = p.get_by_role('dialog')
    expect(d.locator('.atlasNode')).to_have_count(6)
    expect(d.locator('.atlasEdge[data-kind="cite"]')).to_have_count(3)
    pair = d.locator(f'.atlasEdge[data-pair="{"_".join(sorted([a,b]))}"]')
    pair.locator('.atlasHit').click(force=True)
    detail = d.locator('.atlasInspector')
    expect(detail).to_contain_text('同处被引')
    expect(detail).to_contain_text('feedforward control [1–2]')
    expect(detail).to_contain_text('主题相近')
    expect(detail).to_contain_text('feedback control')
    expect(d.locator(f'.atlasEdge[data-pair*="{isolated}"]')).to_have_count(0)
    board = d.locator('.atlasBoard')
    node = d.locator(f'.atlasNode[data-id="{a}"]')
    node.click()
    expect(detail).to_contain_text('Feedback control of resonant networks')
    d.get_by_label('路径终点').select_option(c)
    expect(d.locator('.atlasPath')).to_contain_text('2 步')
    expect(d.locator('.atlasEdge.onPath')).to_have_count(2)
    d.get_by_label('路径终点').select_option(isolated)
    expect(d.locator('.atlasPath')).to_contain_text('没有找到路径')
    d.get_by_label('路径终点').select_option('')
    d.get_by_role('button', name='只看邻居').click()
    expect(d.locator('.atlasNode')).to_have_count(3)
    expect(d.locator(f'.atlasNode[data-id="{source}"]')).to_be_visible()
    d.get_by_role('button', name='全图', exact=True).click()
    expect(d.locator('.atlasNode')).to_have_count(6)
    box = node.locator('circle').first.bounding_box()
    x, y = box['x']+box['width']/2, box['y']+box['height']/2
    p.mouse.move(x, y)
    p.mouse.down()
    p.mouse.move(x+30, y-25, steps=5)
    p.mouse.up()
    expect(node).to_be_visible()
    assert abs(node.locator('circle').first.bounding_box()['x']-box['x']-30) < 2
    scene = board.locator('.atlasScene')
    initial = scene.get_attribute('transform')
    board.hover()
    p.mouse.wheel(0, -160)
    expect(scene).not_to_have_attribute('transform', initial)
    d.get_by_role('button', name='适应画布').click()
    d.get_by_label('找论文').fill('Forest')
    d.locator('.atlasResults button').click()
    expect(detail).to_contain_text('Forest conservation')
    expect(detail).to_contain_text('仅题录')
    p.set_viewport_size({'width': 375, 'height': 790})
    expect(board).to_be_visible()
    assert d.evaluate('d=>d.scrollWidth<=d.clientWidth')
    assert all(url.endswith('/research/inspect') for url in calls)


def test_neighborhood_retrieval_review_and_no_implicit_send(request, monkeypatch):
    from pixnix import ai

    p = request.getfixturevalue('browser_page')
    a, b, _, _, source = library(p)
    root = p.url.split('#')[0]+'api/'
    h = {'X-Pixnix': '1'}
    assert p.request.put(root+'settings', headers=h, data={
        'mode': 'api', 'model': 'test', 'base': 'https://example.org/v1'}).ok
    calls = []

    def answer(cfg, messages, limit):
        calls.append(str(messages))
        return '[S1] 文中比较了两种控制方式。'

    monkeypatch.setattr(ai, 'complete', answer)
    scans = []
    p.on('request', lambda r: scans.append(r.post_data_json) if r.url.endswith('/evidence/scan') else None)
    p.reload()
    p.get_by_role('button', name='论文地图', exact=True).click()
    d = p.get_by_role('dialog')
    d.locator(f'.atlasNode[data-id="{a}"]').click()
    d.locator('.atlasNeighbor').filter(has_text='Feedback control in optical networks').locator('.atlasWhy').click()
    d.get_by_label('沿图提问').fill('这两篇为什么一起被讨论？')
    d.get_by_role('button', name='检索关系原文').click(timeout=1800)
    hit = d.locator('.atlasPassage').filter(has_text='feedforward control')
    expect(hit).to_have_count(1)
    assert scans and {id for scan in scans for id in scan['ids']} == {source}
    assert not calls
    expect(d.locator('.atlasPassage')).not_to_contain_text('doi:10.1234')
    hit.get_by_role('checkbox').check()
    d.get_by_role('button', name='带入联合问答').click()
    expect(d.get_by_label('研究问题')).to_have_value('这两篇为什么一起被讨论？')
    d.get_by_role('button', name='按来源回答').click()
    expect(d).to_contain_text('feedforward control')
    assert not calls
    d.get_by_role('button', name='确认发送').click()
    expect(d.get_by_label('笔记正文')).to_have_value('[S1] 文中比较了两种控制方式。')
    assert len(calls) == 1 and 'feedforward control' in calls[0] and 'grating' not in calls[0]
    assert p.request.get(root+'research/notes').json() == []
    d.get_by_role('button', name='论文地图', exact=True).click()
    expect(d.locator('.atlasPair')).to_contain_text('Feedback control of resonant networks')
    d.get_by_role('button', name='同处被引', exact=True).click()
    d.locator(f'.atlasNode[data-id="{b}"]').click()
    d.locator('.atlasNeighbor').filter(has_text='Feedback control of resonant networks').locator('.atlasWhy').click()
    expect(d.get_by_role('button', name='检索关系原文')).to_be_disabled()


def test_indexed_range_and_expanded_citation_retrieve_the_same_context(request):
    p = request.getfixturevalue('browser_page')
    first, _, _, _, source = library(p)

    # Reflow often compresses a list while the original attachment keeps it expanded.
    def reflow(route):
        response = route.fetch()
        item = response.json()
        for block in item['docs'][0]['blocks']:
            block['en'] = block['en'].replace('[1–2]', '[1, 2]')
        route.fulfill(response=response, json=item)

    p.route('**/api/papers/'+source, reflow)
    p.get_by_role('button', name='论文地图', exact=True).click()
    d = p.get_by_role('dialog')
    d.locator(f'.atlasNode[data-id="{first}"]').click()
    d.locator('.atlasNeighbor[data-kind=cite] .atlasWhy').click()
    expect(d.locator('.atlasInspector')).to_contain_text('引用上下文 · [1, 2]', timeout=1500)
    d.get_by_role('button', name='检索关系原文').click()
    expect(d.locator('.atlasPassage').first).to_contain_text('feedforward control [1–2]')


def test_project_excludes_the_third_party_citing_paper(request):
    p = request.getfixturevalue('browser_page')
    first, second, _, _, source = library(p)
    root = p.url.split('#')[0]+'api/'
    h = {'X-Pixnix': '1'}
    project = p.request.post(root+'projects', headers=h, data={'name': 'Controls'}).json()['id']
    assert p.request.post(root+f'projects/{project}/members', headers=h, data={
        'ids': [first, second], 'action': 'add'}).ok
    p.reload()
    p.get_by_title('查看项目 Controls').click()
    fetched = []
    p.on('request', lambda r: fetched.append(r.url))
    p.get_by_role('button', name='论文地图', exact=True).click()
    d = p.get_by_role('dialog')
    expect(d.get_by_label('研究范围')).to_have_value(project)
    expect(d.locator('.atlasNode')).to_have_count(2)
    expect(d.locator('.atlasEdge[data-kind=topic]')).to_have_count(1)
    assert not any(source in url for url in fetched)
    d.get_by_label('研究范围').select_option('')
    expect(d.locator('.atlasNode')).to_have_count(6)
    expect(d.locator('.atlasEdge[data-kind=together]')).to_have_count(1)
    d.get_by_label('研究范围').select_option(project)
    expect(d.locator('.atlasNode')).to_have_count(2)
    expect(d.locator('.atlasEdge[data-kind=together]')).to_have_count(0)
