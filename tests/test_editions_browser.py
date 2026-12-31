from playwright.sync_api import expect

from tests.test_browser import browser_page  # noqa: F401


def test_versions_and_types_in_compiled_reader(request):
    p = request.getfixturevalue('browser_page')
    api = p.url.split('#')[0] + 'api/'
    headers = {'X-Pixnix': '1'}
    work = p.request.post(api+'files',headers=headers,multipart={'file':{
        'name':'original.txt','mimeType':'text/plain','buffer':b'Original material.'}}).json()
    old = work['docs'][0]['id']
    p.reload()
    p.locator('.entry').filter(has_text=work['title']).get_by_title('文献详情').click()
    detail = p.locator('.detail')
    dlg = p.get_by_role('dialog')
    detail.get_by_title('编辑题录').click()
    dlg.get_by_label('文献类型').select_option('conference',timeout=1800)
    dlg.get_by_label('BibTeX 引用键').fill('Photonics:25')
    dlg.locator('[name=journal]').fill('Light Forum')
    dlg.get_by_role('button',name='保存文献').click()
    expect(detail).to_contain_text('会议论文')
    expect(detail).to_contain_text('Photonics:25')
    export = p.request.post(api+'export/bib',headers=headers,data={'ids':[work['id']]}).text()
    assert '@inproceedings{Photonics:25,' in export and 'booktitle = {Light Forum}' in export
    for title, label, text in [('添加正文版本','定稿','Published copy.'),('添加补充材料','附图','Two figures.'),('添加补充材料','数据','Measured data.')]:
        detail.get_by_role('button',name=title,exact=True).click()
        dlg.get_by_label('附件名称').fill(label)
        dlg.locator('input[type=file]').set_input_files({'name':'same.txt','mimeType':'text/plain','buffer':text.encode()})
        expect(dlg).not_to_be_visible()
        expect(detail).to_contain_text(label)
    assert len(p.request.get(api+'papers/'+work['id']).json()['docs']) == 4
    p.once('dialog',lambda d:d.accept())
    detail.get_by_role('button',name='设为默认正文').click()
    expect(detail.locator('.editionRow').first).to_contain_text('定稿')
    detail.get_by_role('button',name='打开阅读器').click()
    expect(p.locator('.viewport')).to_contain_text('Published copy.')
    switch = p.get_by_label('切换附件版本')
    switch.select_option(old)
    expect(p.locator('.viewport')).to_contain_text('Original material.')
    p.reload()
    expect(p.locator('.viewport')).to_contain_text('Original material.')
    switch.select_option(index=3)
    expect(p.locator('.viewport')).to_contain_text('Measured data.')
    p.set_viewport_size({'width':390,'height':780})
    p.get_by_title('切换目录').click()
    expect(switch).to_be_visible()
    assert switch.evaluate('s=>s.getBoundingClientRect().right<=innerWidth')
