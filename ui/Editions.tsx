import { useState } from "react";
import { ArrowUpRight, FilePlus2, FileText } from "lucide-react";
import { api, fail, useDesk, type Doc, type Paper } from "./core";
import { safeUrl } from "./MetadataDetails";
import "./editions.css";

export function editionName(d: Doc) {
  const role = ({ main: "默认正文", version: "正文版本", supp: "补充材料", abstract: "摘要", revision: "校订版" }[d.part] || "附件");
  return [role, d.label || d.filename].filter(Boolean).join(" · ");
}

export default function Editions({ paper }: { paper: Paper }) {
  const { read, pop, refresh, toast } = useDesk();
  const [busy, setBusy] = useState(false);
  const main = paper.docs.find(d => d.part === "main");
  const docs = paper.docs.filter(d => ["main", "version", "supp"].includes(d.part));
  async function promote(d: Doc) {
    if (busy || !main || !confirm(`将「${d.label || d.filename}」设为默认正文？原正文仍会保留，批注和译文不会跨版本移动。`)) return;
    setBusy(true);
    try {
      await api(`papers/${paper.id}/primary`, { doc: d.id, expected: main.id });
      localStorage.setItem("doc:" + paper.id, d.id);
      await refresh();
      toast("已切换默认正文，原件均已保留");
    } catch (e) { toast(fail(e)); }
    finally { setBusy(false); }
  }
  return <section className="editions" aria-label="附件与版本">
    <h4>附件与版本</h4>
    {docs.map(d => {
      const url = safeUrl(d.source || "");
      return <div className="editionRow" key={d.id}>
        <div className="row tight">
          <button className="grow editionRead" title={editionName(d)} onClick={() => read(paper.id,d.id)}>
            <FileText/><span>{editionName(d)}</span>
          </button>
          {d.filename && <a className="button" href={`/api/docs/${d.id}/file`} target="_blank" rel="noreferrer"
            title={`打开原件 ${d.filename}`}><ArrowUpRight/></a>}
        </div>
        <div className="row wrap tight">
          {d.label && <small className="truncate" title={d.filename}>{d.filename}</small>}
          {!!d.pages && <small>{d.pages} 页</small>}
          {url && <a href={url} target="_blank" rel="noreferrer" title={url}>来源</a>}
          {d.part === "version" && <button className="link" disabled={busy} onClick={() => promote(d)}>设为默认正文</button>}
        </div>
      </div>;
    })}
    <button className="link attachment" onClick={() => pop({kind:"attach", part:main ? "version" : "main", paper})}>
      <FilePlus2/>{main ? "添加正文版本" : "添加论文正文"}
    </button>
    <button className="link attachment" onClick={() => pop({kind:"attach", part:"supp", paper})}>
      <FilePlus2/>添加补充材料
    </button>
  </section>;
}
