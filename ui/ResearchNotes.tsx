import { useEffect, useState } from "react";
import { api, fail, save, useDesk } from "./core";
import { editionName } from "./Editions";

export type Excerpt = {
  pid: string; doc: string; block: string; page: number | null; quote: string; offset?: number;
  link: string;
};
export type Draft = { title: string; text: string; sources: (Excerpt | null)[]; id?: string; rev?: number };
type Saved = { id: string; title: string; count: number; rev: number; updated: number };
type Detail = Saved & { text: string; sources: ((Excerpt & { id: string }) | null)[] };
export function passage({ pid, doc, block, page, quote, offset }: Excerpt) {
  return { pid, doc, block, page, quote, offset };
}
function restored(note: Detail): Draft {
  return { ...note, sources: note.sources.map(s => s && { ...s, link: `#/research-source/${s.id}` }) };
}
function literal(s: string) {
  return s.replace(/[\\`*_{}[\]()<>#!|]/g, "\\$&").replace(/\r?\n/g, " ");
}

export default function ResearchNotes({ draft, info, dirty, change, replace, setBusy, busy }: {
  draft?: Draft; info: string; dirty: boolean; change: (draft: Draft) => void; replace: (draft?: Draft) => void;
  setBusy: (value: string) => void; busy: boolean;
}) {
  const { papers } = useDesk();
  const [list, setList] = useState<Saved[]>([]), [error, warn] = useState("");
  const [query, search] = useState("");
  const url = "research/notes";
  useEffect(() => {
    let active = true;
    api<Saved[]>(url).then(items => { if (active) setList(items); }).catch(e => { if (active) warn(fail(e)); });
    return () => { active = false; };
  }, [draft?.id, draft?.rev]);
  function label(s: Excerpt) {
    const p = papers.find(p => p.id === s.pid), d = p?.docs.find(d => d.id === s.doc);
    return `${p?.title || "来源已变化"} · ${d ? editionName(d) : "附件"} · ${s.page ? `PDF 第 ${s.page} 页` : s.block}`;
  }
  async function open(id: string) {
    if (dirty && !confirm("放弃当前未保存的笔记？")) return;
    warn(""); setBusy("打开笔记…");
    try { replace(restored(await api<Detail>(`${url}/${id}`))); }
    catch (e) { warn(fail(e)); } finally { setBusy(""); }
  }
  async function persist() {
    if (!draft || busy) return;
    setBusy("保存笔记…"); warn("");
    const {id, title, text, rev, sources} = draft;
    try {
      const note = id ? await api<Detail>(`${url}/${id}`, {title, text, rev}, "PATCH") :
        await api<Detail>(url, {title, text, sources: sources.map(s => passage(s!))});
      replace(restored(note));
    } catch (e) { warn(fail(e)); } finally { setBusy(""); }
  }
  async function remove() {
    if (!draft?.id || busy || !confirm("永久删除这篇笔记和它的来源链接？论文和证据卡不会删除。")) return;
    warn(""); setBusy("删除笔记…");
    try { await api(`${url}/${draft.id}?rev=${draft.rev}`, undefined, "DELETE"); replace(); }
    catch (e) { warn(fail(e)); } finally { setBusy(""); }
  }
  function exportNote(d: Draft) {
    const refs = d.sources.map((s,i) => {
      if (!s) return `S${i+1} · 来源不可用`;
      const doi = papers.find(p => p.id === s.pid)?.doi;
      return `S${i+1} · [${literal(label(s))}](${location.origin}/${s.link})${doi ? ` · DOI: ${literal(doi)}` : ""}\n\n> ${literal(s.quote)}`;
    });
    // Treat generated text as plain text: only the app's own source links are active.
    const prose = d.text.split("\n").map(line => literal(line).replace(/\\\[(S\d+)\\\]/g, "[$1]")).join("  \n");
    const body = `# ${literal(d.title)}\n\n${prose}\n\n## 来源（回链需要原 Pixnix 文献库）\n\n${refs.join("\n\n")}\n`;
    save(new Blob([body], {type: "text/markdown;charset=utf-8"}), "Pixnix-研究笔记.md");
  }
  return <div className="studyNotes">
    <aside>
      <input aria-label="查找笔记" placeholder="按标题查找笔记" value={query} onChange={e => search(e.target.value)}/>
      <div className="scroll">
        {list.filter(n => n.title.toLowerCase().includes(query.toLowerCase().trim())).map(n =>
          <button key={n.id} className={draft?.id === n.id ? "active" : ""} disabled={busy} onClick={() => open(n.id)}>
            {n.title}<small>{n.count} 条来源 · {new Date(n.updated*1000).toLocaleDateString()}</small>
          </button>)}
      </div>
    </aside>
    <section>
      {error && <p role="alert" className="error">{error}</p>}
      {!draft ? <p>从「联合问答」勾选原文后可手写笔记，也可编辑 AI 草稿。这里列出全库已保存的研究笔记。</p> : <>
        {info && <p className="studyInfo">{info}</p>}
        <div className="row wrap tight">
          <input className="grow" maxLength={160} aria-label="笔记标题" placeholder="笔记标题" disabled={busy}
            value={draft.title} onChange={e => change({...draft,title:e.target.value})}/>
          <button className="primary" disabled={busy || !dirty || !draft.title.trim() || !draft.text.trim()} onClick={persist}>保存笔记</button>
          <button className="border" disabled={busy || dirty || !draft.id} onClick={() => exportNote(draft)}>导出 Markdown</button>
        </div>
        <textarea aria-label="笔记正文" rows={10} maxLength={40000} disabled={busy} value={draft.text}
          onChange={e => change({...draft,text:e.target.value})}/>
        <div className="row space"><small>{dirty ? "尚未保存" : "已保存"} · 用 [S1] 等编号引用下方原文，保存后来源顺序固定</small>
          {draft.id && <button className="link" disabled={busy} onClick={remove}>删除笔记</button>}</div>
        {draft.sources.map((s,i) => <div className="studyRef" key={i}>
          {s ? <><a aria-label={`核对来源 S${i+1}`} href={s.link} target="_blank" rel="noreferrer">[S{i+1}] {label(s)} ↗</a>
            <blockquote>{s.quote}</blockquote></> : <small>[S{i+1}] 来源已删除或在回收站中</small>}
        </div>)}
      </>}
    </section>
  </div>;
}
