// Keep the receiving origin fixed. No host access, background scraping, storage or API calls.
browser.action.onClicked.addListener(async tab => {
  try {
    if (!tab.url || !/^https?:\/\//i.test(tab.url)) throw new Error('请在论文网页使用');
    const source = new URL(tab.url);
    if (source.username || source.password || source.origin === 'http://127.0.0.1:7331') {
      throw new Error('请选择普通论文网页');
    }
    source.search = source.hash = '';
    let item;
    try {
      const [frame] = await browser.scripting.executeScript({target: {tabId: tab.id}, files: ['collect.js']});
      item = frame?.result;
    } catch { /* Firefox's PDF viewer does not allow content scripts. */ }
    if (!item || !item.url) {
      if (!/\.pdf$/i.test(source.pathname)) throw new Error('无法读取该页面的题录');
      item = {title: tab.title.slice(0, 2000), url: source.href, pdf: source.href};
    }
    const data = encodeURIComponent(JSON.stringify(item));
    if (data.length > 120000) throw new Error('题录过长，请手动保存');
    await browser.tabs.create({url: 'http://127.0.0.1:7331/#/capture/' + data});
    await browser.action.setBadgeText({tabId: tab.id, text: ''});
    await browser.action.setTitle({tabId: tab.id, title: '保存到 Pixnix'});
  } catch (e) {
    await browser.action.setBadgeText({tabId: tab.id, text: '!'});
    await browser.action.setTitle({tabId: tab.id, title: e.message || '采集未完成'});
  }
});
