import { useEffect, useState } from "react";
import { ArrowLeft, GitMerge, History, RotateCcw, Trash2 } from "lucide-react";
import { api, Busy, fail, Modal, stamp, useDesk, type Paper } from "./core";
import "./library-actions.css";

type Similar = { a: string; b: string; reason: string };
type Merge = { source: string; target: string; oldTitle: string; title: string; created: number };
type Change = { id: string; title: string; pid: string; kind: "attach" | "enrich" | "library-ai"; created: number; fields: string[]; filename: string };
export type Action = "trash" | "history" | "duplicates" | "compare";
const names = { trash: "回收站", history: "整理记录", duplicates: "疑似重复", compare: "对比合并" };
const labels: Record<string, string> = {
  title: "题名", authors: "作者", year: "年份", journal: "出版物", doi: "DOI", collection: "分类",
  tags: "标签", published: "发表日期", volume: "卷", issue: "期", pages: "页码", url: "网址", abstract: "摘要",
};

function data(p: Paper, field: string) {
  const value = p[field as keyof Paper];
  return Array.isArray(value) ? value.join("、") : String(value || "");
}

function Compare({ pair, run, busy }: {
  pair: [Paper, Paper]; busy: boolean;
  run: (work: () => Promise<unknown>, message: string, exit?: boolean) => void;
}) {
  const [reverse, swap] = useState(!pair[0].doi && !!pair[1].doi);
  const [keep, other] = reverse ? [pair[1], pair[0]] : pair;
  const overlap = keep.docs.some((d) => other.docs.some((x) => x.part === d.part));
  const reason = other.doi ? keep.doi ? "DOI 不同，不能合并。" : "请保留含 DOI 的条目。" :
    overlap ? "两篇都有同类附件或摘要，不能自动合并。" : "";
  const fields = Object.keys(labels).filter((k) => data(keep, k) || data(other, k));
  function submit() {
    if (!confirm(`保留《${keep.title}》，将《${other.title}》并入它？可在整理记录中撤销。`)) return;
    const expected = Object.fromEntries(pair.map((p) => [p.id, [p.title, p.doi, ...p.docs.map((d) => d.id)]]));
    run(() => api("merge", { target: keep.id, source: other.id, expected }), "已合并，可在整理记录中撤销", true);
  }
  return <>
    <p className="note">保留左列题录和引用 ID，右列只补缺项。标签取并集，附件和批注保留。不同版本请分开管理。</p>
    <div className="compareGrid">
      <strong>保留</strong><strong>并入</strong>
      {fields.map((k) => <div className="compareField" key={k}>
        <small>{labels[k]}</small>
        <div>{data(keep, k) || "—"}</div>
        <div className={!data(keep, k) ? "link" : ""}>{data(other, k) || "—"}</div>
      </div>)}
      <div className="compareField">
        <small>附件和批注</small>
        {[keep, other].map(p => <div key={p.id}>{p.docs.map(d => d.filename || d.part).join("、") || "无附件"} · {p.noteCount} 条批注</div>)}
      </div>
    </div>
    {reason && <p className="error">{reason}</p>}
    <div className="row space actionFoot">
      <button className="border" onClick={() => swap(!reverse)} disabled={busy}>交换保留项</button>
      <button className="primary" disabled={busy || !!reason} onClick={submit}><GitMerge/>确认合并</button>
    </div>
  </>;
}

export default function LibraryActions({ mode, selected, close }: {
  mode: Action; selected: Paper[]; close: () => void;
}) {
  const { papers, refresh, toast } = useDesk();
  const [trash, setTrash] = useState<(Paper & { deleted: number })[]>([]);
  const [pairs, setPairs] = useState<Similar[]>([]);
  const [merges, setMerges] = useState<Merge[]>([]);
  const [changes, setChanges] = useState<Change[]>([]);
  const [pair, compare] = useState<[Paper, Paper] | null>(
    mode === "compare" && selected.length === 2 ? [selected[0], selected[1]] : null,
  );
  const [error, warn] = useState("");
  const [busy, wait] = useState(false);
  const [loading, pending] = useState(true);
  const [version, reload] = useState(0);
  const [term, query] = useState("");
  useEffect(() => {
    let active = true;
    async function load() {
      if (mode === "trash") {
        const items = await api<(Paper & { deleted: number })[]>("trash");
        if (active) setTrash(items);
      } else if (mode === "history") {
        const [a,b] = await Promise.all([api<Merge[]>("merges"), api<Change[]>("intake/history")]);
        if (active) { setMerges(a); setChanges(b); }
      } else if (mode === "duplicates") {
        const items = await api<Similar[]>("duplicates");
        if (active) setPairs(items);
      }
    }
    load().catch(e => { if (active) warn(fail(e)); }).finally(() => { if (active) pending(false); });
    return () => { active = false; };
  }, [mode, version]);
  async function run(work: () => Promise<unknown>, message: string, exit = false) {
    if (busy || loading) return;
    wait(true); warn("");
    try {
      await work();
      await refresh();
      toast(message);
      if (exit) close();
      else { pending(true); reload(v => v+1); }
    } catch (e) { warn(fail(e)); } finally { wait(false); }
  }
  const byId = new Map(papers.map(p => [p.id, p]));
  const items = trash.filter(p => [p.title,p.authors,p.doi].join(" ").toLowerCase().includes(term.trim().toLowerCase()));
  const history = [...merges, ...changes].sort((a,b) => b.created-a.created);
  return <Modal title={pair ? names.compare : names[mode]} close={() => {if (!busy) close();}} wide>
    <div className="libraryActions stack">
      {error && <div role="alert" className="error">{error}</div>}
      {loading ? <Busy /> : pair ? <>
        {mode === "duplicates" && <button className="link backToPairs" disabled={busy} onClick={()=>{compare(null);warn("");}}><ArrowLeft/>返回候选</button>}
        <Compare pair={pair} busy={busy} run={run}/>
      </> : mode === "trash" ? <>
        <p className="note">恢复会保留原 ID、附件和阅读记录。永久删除不可撤销，建议先备份。</p>
        {!!trash.length && <input aria-label="搜索回收站" placeholder="搜索题名、作者或 DOI" value={term} onChange={e => query(e.target.value)}/>}
        {!items.length && !error && <p className="empty">{trash.length ? "没有匹配的条目" : "回收站为空"}</p>}
        {items.map(p => <div className="manageRow" key={p.id}>
          <div className="grow"><b>{p.title}</b><small>{stamp(p.deleted)} · {p.docs.length} 份文档 · {p.noteCount} 条批注</small></div>
          <button className="border" disabled={busy} onClick={() => run(() => api(`trash/${p.id}/restore`, {}), "已恢复文献")}><RotateCcw/>恢复</button>
          <button className="danger" disabled={busy} onClick={() => {
            if (confirm(`永久删除《${p.title}》及库内附件、证据卡、译文、批注、对话和笔记？此操作不可撤销。`))
              run(() => api(`trash/${p.id}`, {confirm:p.id}, "DELETE"), "已永久删除");
          }}><Trash2/>永久删除</button>
        </div>)}
      </> : mode === "history" ? <>
        <p className="note">记录 AI 整理、PDF 关联、题录补全与合并。可逐条撤销，已修改的字段不会被覆盖。撤销关联仅移除库内副本，已产生批注等内容时会阻止撤销。</p>
        {!history.length && !error && <p className="empty">还没有整理记录</p>}
        {history.map(item => {
          const merge = "source" in item;
          const label = merge ? "合并" : item.kind === "attach" ? "关联" : item.kind === "library-ai" ? "AI 整理" : "补全";
          const url = merge ? `merge/${item.source}/undo` : `intake/undo/${item.id}`;
          return <div key={url} className="manageRow">
            <div className="grow"><b>{item.title}</b><small>{stamp(item.created)} · {label} · {merge ? item.oldTitle : item.filename || item.fields.map(k=>labels[k] || k).join("、")}</small></div>
            <button className="border" disabled={busy} onClick={() => {
              if (confirm(`确认撤销《${item.title}》的${label}操作？`)) run(() => api(url, {}), `已撤销${label}`);
            }}><History/>撤销{label}</button>
          </div>;
        })}
      </> : <>
        <p className="note">按文件指纹、去标点题名和相似标题筛选。仅供核对，不会自动合并。也可以勾选任意两篇手动对比。</p>
        {!pairs.length && !error && <p className="empty">没有发现疑似重复文献</p>}
        {pairs.map(({a,b,reason}) => {
          const first = byId.get(a), second = byId.get(b);
          return first && second && <div key={a+b} className="manageRow">
            <div className="grow"><small>{reason}</small><b>{first.title}</b><b>{second.title}</b></div>
            <button className="border" onClick={()=>compare([first,second])}>对比合并</button>
          </div>;
        })}
      </>}
    </div>
  </Modal>;
}
