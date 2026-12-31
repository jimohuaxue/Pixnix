// Runs in the active tab's isolated world, only after an explicit browser action.
(() => {
  const meta = new Map();
  for (const el of document.querySelectorAll('meta[name], meta[property]')) {
    const key = (el.name || el.getAttribute('property') || '').toLowerCase();
    const value = el.content.trim().replace(/\s+/g, ' ');
    if (!value || !/^(citation_|dc\.|dcterms\.|og:title|author$)/.test(key)) continue;
    const values = meta.get(key) || [];
    if (values.length < 150) values.push(value.slice(0, 2000));
    meta.set(key, values);
  }
  const field = (...names) => names.map(name => meta.get(name)).find(Boolean) || [];
  const first = (...names) => field(...names)[0] || '';
  const clean = value => {
    if (!value) return '';
    try {
      const u = new URL(value, location.href);
      if (!/^https?:$/.test(u.protocol) || u.username || u.password) return '';
      u.search = u.hash = '';
      return u.href.length <= 2048 ? u.href : '';
    } catch { return ''; }
  };
  const date = first('citation_publication_date', 'citation_date', 'dc.date', 'dcterms.issued');
  const ids = field('citation_doi', 'dc.identifier', 'dcterms.identifier');
  const doi = ids.map(s => s.replace(/^(?:doi:\s*|https?:\/\/(?:dx\.)?doi\.org\/)/i, ''))
    .find(s => /^10\.\d{4,9}\/[^\s?#]+$/i.test(s) && s.length <= 512);
  const start = first('citation_firstpage');
  const end = first('citation_lastpage');
  const arxiv = /^(?:www\.)?arxiv\.org$/.test(location.hostname) &&
    location.pathname.match(/^\/abs\/([a-z0-9.\/-]+)$/i);
  const conference = first('citation_conference_title', 'citation_inbook_title');
  return {
    itemType: conference ? 'conference' : arxiv ? 'preprint' : 'journal',
    archive: arxiv ? 'arXiv' : '', eprint: arxiv ? arxiv[1].slice(0,100) : '',
    publisher: first('citation_publisher', 'dc.publisher').slice(0,400),
    title: (first('citation_title', 'dc.title', 'dcterms.title', 'og:title') || document.title).trim().slice(0, 2000),
    authors: [...new Set(field('citation_author', 'dc.creator', 'dcterms.creator', 'author'))].join('; ').slice(0, 4000),
    journal: (conference || first('citation_journal_title', 'dc.source')).slice(0, 400),
    doi: doi?.toLowerCase() || '', year: date.match(/\b\d{4}\b/)?.[0] || '',
    volume: first('citation_volume').slice(0, 80), issue: first('citation_issue').slice(0, 80),
    pages: (start && end && start !== end ? `${start}-${end}` : start).slice(0, 100),
    url: clean(location.href),
    pdf: clean(first('citation_pdf_url') || (arxiv ? `/pdf/${arxiv[1]}` : '')),
  };
})()
