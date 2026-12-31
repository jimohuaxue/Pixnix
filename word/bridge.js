// The document's tagged controls, not pane state, are the source of truth.
const CITE = 'pixnix:cite:';
const BIB = 'pixnix:bibliography';
const validId = id => typeof id === 'string' && /^[a-f\d]{32}$/i.test(id);

export async function updateWord(word, format, newId = null, {replace = false, refreshOnly = false} = {}) {
  return word.run(async context => {
    const {document} = context;
    const body = document.body;
    const controls = body.contentControls;
    controls.load('items/id,items/tag,items/cannotEdit');
    // Never replace selected prose. Collapse to its end before inserting.
    const selection = newId === null ? null : document.getSelection();
    const caret = replace ? null : selection?.getRange('End');
    const parent = (caret || selection)?.parentContentControlOrNullObject;
    parent?.load('id');
    const location = caret && body.getRange().compareLocationWith(caret);
    await context.sync();

    const cites = [];
    let bibliography;
    for (const control of controls.items) {
      const tag = control.tag || '';
      if (tag !== BIB && !tag.startsWith(CITE)) continue;
      if (control.cannotEdit) throw Error('Pixnix 控件已锁定，请解除锁定后重试。');
      if (tag === BIB) {
        if (bibliography) throw Error('找到多份 Pixnix 参考文献，请只保留一份。');
        bibliography = control;
      } else {
        cites.push({id: tag.slice(CITE.length), control});
      }
    }

    let target;
    if (replace) {
      if (!validId(newId)) throw Error('文献 ID 无效。');
      if (!parent.isNullObject) {
        target = cites.find(c => c.control.id === parent.id);
      } else {
        // Selecting an entire control can put the selection outside its contents.
        const locations = cites.map(c => c.control.getRange().compareLocationWith(selection));
        await context.sync();
        target = cites.find((_, i) => locations[i].value === 'Equal');
      }
      if (!target) throw Error('请在正文中选中一条 Pixnix 引用，或将光标放在引用内。');
      target.id = newId;
    } else if (caret) {
      if (!parent.isNullObject || location.value === 'Unrelated') {
        throw Error('请将光标移到正文中，避开已有的内容控件。');
      }
      // Determine the prospective order first. Failed requests must not leave
      // placeholders or replace a user's existing bibliography.
      const relations = cites.map(c => c.control.getRange().compareLocationWith(caret));
      if (relations.length) await context.sync();
      const next = relations.findIndex(r => ['After', 'AdjacentAfter', 'ContainsStart'].includes(r.value));
      cites.splice(next < 0 ? cites.length : next, 0, {id: newId});
    }
    const ids = [...new Set(cites.map(c => c.id))];
    if (!ids.length && refreshOnly && !bibliography) return {count: 0, hasList: false};
    if (!ids.length) throw Error('正文中没有 Pixnix 引用。请先插入引用，或手动移除旧书目。');
    if (!ids.every(validId)) throw Error('文献 ID 无效，请检查 Pixnix 引用控件。');
    const {entries, inline, canonical = ids} = await format(ids);
    const valid = a => Array.isArray(a) && a.every(s => typeof s === 'string' && s.trim());
    if (!Array.isArray(canonical) || canonical.length !== ids.length || !canonical.every(validId) ||
        !valid(entries) || entries.length !== new Set(canonical).size ||
        !valid(inline) || inline.length !== ids.length) {
      throw Error('返回的文献与请求不一致，请检查文献库。');
    }

    const labels = new Map(ids.map((id, i) => [id, inline[i]]));
    if (target) target.control.tag = CITE + target.id;
    let added;
    for (const cite of cites) {
      if (!cite.control) {
        added = caret.insertContentControl();
        added.tag = CITE + cite.id;
        added.title = 'Pixnix 引用';
        cite.control = added;
      }
      cite.control.insertText(labels.get(cite.id), 'Replace');
    }
    if (!bibliography && newId === null && !refreshOnly) {
      bibliography = body.insertParagraph('', 'End').insertContentControl();
      bibliography.tag = BIB;
      bibliography.title = 'Pixnix 参考文献';
    }
    if (bibliography) bibliography.insertText(['参考文献', ...entries].join('\r'), 'Replace');
    if (added) added.getRange('After').select();
    await context.sync();
    return {count: entries.length, hasList: Boolean(bibliography)};
  });
}
