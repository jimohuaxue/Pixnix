"""No provider requests until the library user explicitly starts a lookup."""

from playwright.sync_api import expect

from tests.test_browser import browser_page  # noqa: F401


def test_lookup_requires_confirmation_and_only_receives_missing_papers(request):
    page = request.getfixturevalue('browser_page')
    host = page.url.split('#')[0]
    headers = {'X-Pixnix': '1'}
    work = page.request.post(host+'api/papers', headers=headers,
                             data={'title':'Open paper', 'doi':'10.1234/optics'}).json()
    assert page.request.post(host+'api/files', headers=headers, multipart={'file':{
        'name':'existing.txt','mimeType':'text/plain','buffer':b'Already stored'}}).ok
    calls = []

    def intercept(route):
        calls.append(route.request.post_data_json)
        route.fulfill(status=503, json={'detail':'测试：连接暂时中断'})

    page.route('**/api/open-access', intercept)
    page.reload()
    page.get_by_label('全选', exact=True).check()
    page.locator('.tablehead').get_by_role('button', name='查找全文').click()
    dialog = page.get_by_role('dialog')
    expect(dialog).to_contain_text('Open paper')
    expect(dialog).not_to_contain_text('Already stored')
    expect(dialog).to_contain_text('10.1234/optics')
    page.keyboard.press('Escape')
    assert not calls
    page.locator('.tablehead').get_by_role('button', name='查找全文').click()
    dialog.get_by_role('button', name='查询开放全文').click()
    expect(dialog).to_contain_text('测试：连接暂时中断')
    assert calls == [{'pid':work['id'], 'doi':work['doi']}]
    assert page.request.get(host+'api/papers/'+work['id']).json()['docs'] == []


def test_open_access_to_local_pdf_needs_intake_confirmation(request, monkeypatch):
    import httpx

    from pixnix import preferences
    from tests.test_intake_browser import pdf

    calls = []
    doi = '10.1234/photonic'
    url = 'https://repository.example.org/full.pdf'

    def respond(req):
        calls.append(req.url.host)
        return httpx.Response(200, json={'doi':doi, 'open_access':{'is_oa':True},
                                         'locations':[{'is_oa':True, 'pdf_url':url}]})

    monkeypatch.setattr(preferences, 'network', lambda _: {'transport':httpx.MockTransport(respond)})
    page = request.getfixturevalue('browser_page')
    host = page.url.split('#')[0]
    paper = page.request.post(host+'api/papers',headers={'X-Pixnix':'1'},
                              data={'title':'Optical coupling', 'doi':doi}).json()
    page.reload()
    page.locator('.entry').filter(has_text=paper['title']).get_by_title('文献详情').click()
    page.locator('.detail').get_by_role('button', name='查找全文', exact=True).click()
    dialog = page.get_by_role('dialog')
    expect(dialog).to_contain_text('OpenAlex')
    assert not calls
    dialog.get_by_role('button',name='查询开放全文').click()
    link = dialog.get_by_role('link', name='开放 PDF')
    expect(link).to_have_attribute('href', url)
    expect(link).to_have_attribute('rel', 'noreferrer')
    page.set_viewport_size({'width':390,'height':740})
    assert dialog.evaluate('el=>el.scrollWidth<=el.clientWidth')
    with page.expect_file_chooser() as chooser:
        dialog.get_by_role('button',name='选择已下载的 PDF').click()
    local = pdf(paper['title'], doi)
    chooser.value.set_files(local)
    confirm = dialog.get_by_role('button',name='确认附加')
    expect(confirm).to_be_enabled()
    detail_url = host+'api/papers/'+paper['id']
    assert page.request.get(detail_url).json()['docs'] == []
    confirm.click()
    expect(dialog).not_to_be_visible()
    doc, = page.request.get(detail_url).json()['docs']
    assert page.request.get(host+'api/docs/'+doc['id']+'/file').body() == local['buffer']
    assert calls == ['api.openalex.org']
