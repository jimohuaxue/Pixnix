from playwright.sync_api import expect

from tests.test_browser import browser_page  # noqa: F401
from tests.test_pdf_reader import original  # noqa: F401


def test_review_confirm_save_reopen_export_and_cancel(request, monkeypatch):
    from pixnix import ai

    p, _ = request.getfixturevalue('original')
    calls = []

    def complete(cfg, messages, limit):
        calls.append(messages)
        return '[S1] 讨论了耦合器。\n[S2] 第二项材料也涉及耦合器。\n[S9] 虚构来源。'

    monkeypatch.setattr(ai, 'complete', complete)
    base = p.url.split('#')[0]
    h = {'X-Pixnix': '1'}
    study = p.request.post(base+'api/files', headers=h, multipart={'file': {
        'name': 'test.md', 'mimeType': 'text/markdown', 'buffer': b'# Another design\n\nA second coupler.\n\nPrivate material.'}})
    assert study.ok
    p.goto(base+'#/library')
    expect(p.locator('.entry')).to_have_count(3)
    p.get_by_label('全选', exact=True).check()
    p.locator('.tablehead').get_by_role('button', name='联合研究').click(timeout=2000)
    dlg = p.get_by_role('dialog')
    dlg.get_by_label('检索关键词').fill('coupler')
    dlg.get_by_role('button', name='查找原文').click()
    expect(dlg.locator('.studyHit')).to_have_count(4)
    expect(dlg).to_contain_text('缺正文 1')
    dlg.locator('.studyHit').filter(has_text='Photonic device 2').get_by_role('checkbox').check()
    dlg.locator('.studyHit').filter(has_text='A second coupler').get_by_role('checkbox').check()
    dlg.get_by_label('研究问题').fill('如何实现耦合？')
    prompt = dlg.get_by_role('button', name='生成综述初稿')
    prompt.click()
    expect(dlg).to_contain_text('https://example.org/v1')
    dlg.get_by_role('button', name='取消发送').click()
    assert not calls
    prompt.click()
    dlg.get_by_role('button', name='确认发送').click()
    expect(dlg.get_by_label('笔记正文')).to_have_value('[S1] 讨论了耦合器。\n[S2] 第二项材料也涉及耦合器。')
    assert len(calls) == 1 and 'Private material' not in str(calls) and 'Photonic device 1' not in str(calls)
    assert p.request.get(base+'api/research/notes').json() == []
    dlg.get_by_label('笔记标题').fill('耦合方案')
    dlg.get_by_role('button', name='保存笔记').click()
    expect(dlg.get_by_role('button', name='导出 Markdown')).to_be_enabled()
    p.reload()
    p.get_by_role('button', name='研究工作台').click()
    dlg.get_by_role('button', name='研究笔记').click()
    dlg.get_by_role('button', name='耦合方案').click()
    with p.expect_popup() as tab:
        dlg.get_by_role('link', name='核对来源 S1', exact=True).click()
    expect(tab.value.get_by_label('跳转 PDF 页码')).to_have_value('2')
    expect(tab.value.locator('.pdfHit').first).to_be_in_viewport()
    tab.value.close()
    with p.expect_download() as dl:
        dlg.get_by_role('button', name='导出 Markdown').click()
    text = dl.value.path().read_text()
    assert '耦合方案' in text and 'Photonic device 2' in text and 'A second coupler' in text
    assert text.count('#/research-source/') == 2 and '虚构来源' not in text
    p.set_viewport_size({'width': 375, 'height': 780})
    assert dlg.evaluate('el => el.scrollWidth <= el.clientWidth')
    dlg.get_by_label('笔记正文').fill('未保存的更改')
    p.once('dialog', lambda d: d.dismiss())
    p.keyboard.press('Escape')
    expect(dlg.get_by_label('笔记正文')).to_have_value('未保存的更改')
    assert len(calls) == 1


def test_local_reference_graph_and_source_library(request):
    p = request.getfixturevalue('browser_page')
    root = p.url.split('#')[0]+'api/'
    h = {'X-Pixnix': '1'}
    cited = p.request.post(root+'papers', headers=h, data={'title': 'Cited device', 'doi': '10.1234/mesh'}).json()
    source = p.request.post(root+'files', headers=h, multipart={'file': {
        'name': 'mesh.md', 'mimeType': 'text/markdown', 'buffer': b'# Mesh design\n\nMeasured 0.5 dB.\n\n## References\n\n[1] Writer, device. doi:10.1234/mesh'}}).json()
    doc = p.request.get(root+'papers/'+source['id']).json()['docs'][0]
    block = next(b['id'] for b in doc['blocks'] if 'Measured' in b['en'])
    assert p.request.post(root+'evidence', headers=h, data={'pid': source['id'], 'doc': doc['id'], 'block': block,
                          'metric': '损耗', 'value': '0.5 dB', 'quote': 'Measured 0.5 dB.'}).ok
    p.reload()
    p.get_by_role('button', name='研究工作台').click()
    d = p.get_by_role('dialog')
    d.get_by_role('button', name='引用图谱').click()
    expect(d).to_contain_text('1 条库内引用')
    d.locator('.studyEdge button').click()
    expect(d.locator('.studyNode')).to_contain_text(cited['title'])
    d.locator('.studyEdge summary').click()
    expect(d.locator('.studyEdge details')).to_contain_text('10.1234/mesh')
    d.get_by_role('button', name='差异复核').click()
    expect(d).to_contain_text('暂未发现')
    d.get_by_role('button', name='联合问答').click()
    d.get_by_text('从证据卡选原文', exact=False).click()
    d.locator('.studyHit input').check()
    d.get_by_role('button', name='手写笔记').click()
    expect(d.get_by_label('笔记正文')).to_have_value('[S1] ')
    d.get_by_label('笔记正文').fill('[S1] 损耗 0.5 dB\n![外部图](https://example.org/plot.png)')
    d.get_by_role('button', name='保存笔记').click()
    expect(d.get_by_role('button', name='导出 Markdown')).to_be_enabled()
    with p.expect_download() as download:
        d.get_by_role('button', name='导出 Markdown').click()
    text = download.value.path().read_text()
    assert '![外部图](' not in text and '[S1]' in text and '#/research-source/' in text
    p.once('dialog', lambda dialog: dialog.accept())
    d.get_by_role('button', name='删除笔记').click()
    expect(d.get_by_label('笔记标题')).to_have_count(0)
    assert len(p.request.get(root+'evidence').json()) == 1
