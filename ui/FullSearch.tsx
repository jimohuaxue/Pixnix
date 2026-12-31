import { useEffect, useRef, useState } from "react";
import { ArrowUpRight, ChevronLeft, ChevronRight, RefreshCw, Search } from "lucide-react";
import { api, Busy, fail, Modal, useDesk, type Paper, type PdfBox } from "./core";
import { editionName } from "./Editions";
import "./full-search.css";

const sources = {
  all: "全部来源", meta: "题录", original: "原文", zh: "译文", note: "批注",
  notebook: "Typst 笔记", formula: "公式", chat: "对话",
};
type Kind = keyof typeof sources;
export type SearchState = { q: string; kind: Kind; offset: number };
export type SearchHit = {
  pid: string; title: string; kind: Kind; doc: string; block: string;
  page: number | null; snippet: string; region?: PdfBox | null; offset?: number;
};
type Result = { term: string; items: SearchHit[]; total: number; engine: "fts5" | "scan" };
const size = 20;

function excerpt(text: string, term: string) {
  const at = text.toLowerCase().indexOf(term.toLowerCase());
  if (!term || at < 0) return text;
  return <>{text.slice(0, at)}<mark>{text.slice(at, at + term.length)}</mark>{text.slice(at + term.length)}</>;
}

export default function FullSearch({ state, set, open, close }: {
  state: SearchState;
  set: (next: SearchState) => void;
  open: (hit: SearchHit, paper: Paper) => void;
  close: () => void;
}) {
  const { papers } = useDesk();
  const [notice, inform] = useState("");
  const { q, kind, offset } = state;
  const term = q.trim();
  const [data, result] = useState<Result>();
  const [error, problem] = useState("");
  const [busy, rebuilding] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const byId = new Map(papers.map(p => [p.id, p]));
  useEffect(() => { input.current?.focus(); }, []);
  useEffect(() => {
    let live = true;
    result(undefined);
    problem("");
    if (!term || busy) return;
    const timer = setTimeout(async () => {
      try {
        const params = new URLSearchParams({ q: term, kind, offset: String(offset), limit: String(size) });
        const found = await api<Result>(`search?${params}`);
        if (!live) return;
        if (offset && offset >= found.total) set({ ...state, offset: 0 });
        else {
          result(found);
          if (list.current) list.current.scrollTop = 0;
        }
      } catch (e) {
        if (live) problem(fail(e));
      }
    }, 160);
    return () => { live = false; clearTimeout(timer); };
  }, [term, kind, offset, busy]);
  async function rebuild() {
    inform("");
    rebuilding(true);
    try {
      const res = await api<{ passages: number }>("search/rebuild", {});
      inform(`本地索引已重建 · ${res.passages} 条内容`);
    } catch (e) { inform(fail(e)); }
    finally { rebuilding(false); }
  }
  return <Modal title="全库检索" wide close={close}>
    <div className="fullSearch">
      <div className="row searchControls">
        <label className="row grow"><Search />
          <input ref={input} aria-label="全库关键词" className="grow" maxLength={256}
            value={q} placeholder="输入关键词，在所有文献中查找"
            onChange={e => set({ q: e.target.value, offset: 0, kind })} />
        </label>
        <select aria-label="检索范围" value={kind}
          onChange={e => set({ q, kind: e.target.value as Kind, offset: 0 })}>
          {Object.entries(sources).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select>
      </div>
      <div className="row space searchSummary">
        <small aria-live="polite">{busy ? "正在重建…" : data ? `${data.total} 条匹配 · ${data.engine === "fts5" ? "本地索引" : "本地扫描"}` : "搜索仅在本机进行"}</small>
        <button onClick={rebuild} disabled={busy} title="只重新生成内存索引，不改动文献"><RefreshCw className="small"/>重建索引</button>
      </div>
      {notice && <small role="status">{notice}</small>}
      <div ref={list} className="scroll searchResults">
        {error ? <p role="alert" className="error">{error}</p> : busy ? <Busy text="正在重建本地索引…"/> :
          !term ? <p className="muted">试试「分束比」，或组合筛选：year:2020-2025 has:pdf MZI。支持 author:、journal:、project:、tag: 和 has:notes。</p> :
          !data ? <Busy text="正在检索…"/> : !data.total ? <p className="muted">没有匹配的片段。试试缩短关键词或切换检索范围。</p> :
          data.items.map((hit, i) => {
            const paper = byId.get(hit.pid);
            const doc = paper?.docs.find(d => d.id === hit.doc);
            const part = doc && editionName(doc);
            const label = [part, sources[hit.kind], hit.page ? `第 ${hit.page} 页` : ""].filter(Boolean).join(" · ");
            const stale = !paper || (hit.doc && !doc);
            return <button key={i} className="searchHit" disabled={!!stale}
              onClick={() => paper && open(hit, paper)}>
              <span className="row space"><strong>{hit.title}</strong><ArrowUpRight className="small"/></span>
              <small>{stale ? "文献已变动，请刷新文献库" : label}</small>
              <span>{excerpt(hit.snippet, data.term)}</span>
            </button>;
          })}
      </div>
      {data && data.total > size && <nav className="row libraryPages" aria-label="片段分页">
        <small className="grow">{offset + 1}–{offset + data.items.length} / {data.total}</small>
        <button disabled={!offset} onClick={() => set({ ...state, offset: offset - size })}><ChevronLeft/>上一页</button>
        <button disabled={offset + size >= data.total} onClick={() => set({ ...state, offset: offset + size })}>下一页<ChevronRight/></button>
      </nav>}
    </div>
  </Modal>;
}
