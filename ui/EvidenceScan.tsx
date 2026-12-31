import { useEffect, useRef, useState, type FormEvent } from "react";
import { ArrowLeft, ArrowUpRight, Search, Sparkles } from "lucide-react";
import { api, fail, Modal, modelHint, modelTarget, useDesk, type Paper } from "./core";
import { editionName } from "./Editions";
import type { Anchor, Card, Editor } from "./Evidence";

type Hit = Pick<Anchor, "doc" | "page" | "block" | "quote"> & {
  source: string; quantities: string[]; targets: string[]; clipped: boolean;
};
const statuses = {found: "找到候选", missing: "缺正文", none: "未命中", unreadable: "无可读文字", unavailable: "文献已变化"};
type Result = { pid: string; status: keyof typeof statuses; hits: Hit[]; limited: boolean };
type Suggestion = { value: string; condition: string };
type Review = { anchor: Anchor; source: string; value: string; condition: string };

function anchor(pid: string, h: Hit): Anchor {
  return { pid, doc: h.doc, block: h.block, quote: h.quote, page: h.page, region: null, side: "en" };
}

export default function EvidenceScan({ papers, metrics, cards, onSave, back, editor: Edit }: {
  papers: Paper[]; metrics: string[]; cards: Card[]; onSave: (card: Card) => void;
  back: () => void; editor: typeof Editor;
}) {
  const { cfg } = useDesk();
  const [metric, setMetric] = useState(metrics[0] || "插入损耗"), [aliases, setAliases] = useState("");
  const [all, setAll] = useState(false), [limit, setLimit] = useState(5);
  const [results, setResults] = useState<Result[]>([]), [searched, setSearched] = useState("");
  const [selected, setSelected] = useState<string[]>([]), [progress, setProgress] = useState("");
  const [error, warn] = useState(""), [review, setReview] = useState<Review>();
  const [suggestions, setSuggestions] = useState<Record<string, Suggestion | string>>({});
  const run = useRef(0);
  useEffect(() => () => { run.current++; }, []);
  const byId = new Map(papers.map(p => [p.id, p]));
  const found = results.filter(r => r.hits.length);
  const candidates = found.flatMap(r => r.hits.map(hit => ({pid: r.pid, hit})));
  const chosen = candidates.filter(c => selected.includes(c.hit.source));
  const busy = !!progress;
  function stop() {
    run.current++;
    setProgress("");
    warn("已停止排队。已提交的请求可能仍会完成，不会自动入库。");
  }
  function close() {
    if (!busy || confirm("停止后续请求并返回对比表？已保存的证据不受影响。")) {
      run.current++;
      back();
    }
  }
  async function scan(e: FormEvent) {
    e.preventDefault();
    if (busy || !metric.trim() || !papers.length) return;
    const id = ++run.current;
    const terms = aliases.split(/[,，;；]/).map(t => t.trim()).filter(Boolean);
    if (terms.length > 12 || terms.some(t => t.length > 80)) return warn("最多 12 个别名，每个不超过 80 字。");
    setSearched(metric.trim()); setResults([]); setSelected([]); setSuggestions({}); warn("");
    try {
      for (let i = 0; i < papers.length; i += 5) {
        setProgress(`本机检索 ${i} / ${papers.length} 篇`);
        const batch = await api<Result[]>("evidence/scan", {
          ids: papers.slice(i, i + 5).map(p => p.id), metric: metric.trim(), aliases: terms,
          attachments: all ? "all" : "main", limit,
        });
        if (id !== run.current) return;
        setResults(prev => [...prev, ...batch]);
      }
    } catch (e) { if (id === run.current) warn(fail(e)); }
    finally { if (id === run.current) setProgress(""); }
  }
  async function extract() {
    if (busy || !chosen.length || chosen.length > 20) return;
    if (!cfg.configured) return warn(modelHint(cfg));
    if (!confirm(`向 ${cfg.base}（${cfg.model}）逐条发送「${searched}」和勾选的 ${chosen.length} 段原文？不发送其他段落、文件或笔记。\n\n` +
      chosen.map(({hit}, i) => `${i+1}. ${hit.quote}`).join("\n\n"))) return;
    const id = ++run.current;
    warn("");
    for (const [i, {pid, hit}] of chosen.entries()) {
      setProgress(`AI 提取 ${i + 1} / ${chosen.length}`);
      let result: Suggestion | string;
      try {
        result = await api<Suggestion>("evidence/suggest", { ...anchor(pid, hit), metric: searched,
          ...modelTarget(cfg) });
      } catch (e) { result = fail(e); }
      if (id !== run.current) return;
      setSuggestions(prev => ({ ...prev, [hit.source]: result }));
    }
    setProgress(""); setSelected([]);
  }
  if (review) return <Edit anchor={review.anchor} metrics={metrics} review={{ metric: searched,
    value: review.value, condition: review.condition }} close={() => setReview(undefined)} saved={card => {
      setSelected(prev => prev.filter(id => id !== review.source));
      onSave(card); setReview(undefined);
    }}/>;
  return <Modal title="批量找参数" close={close} wide>
    <div className="evidenceDesk evidenceScan">
      <div className="row space wrap"><button className="link" onClick={close}><ArrowLeft/>返回对比</button>
        <small>范围：{papers.length} 篇 · 仅读取本机原文</small></div>
      <form onSubmit={scan}>
        <fieldset disabled={busy}>
          <label className="field">目标指标<input required autoFocus list="scanTerms" maxLength={80}
            value={metric} onChange={e => setMetric(e.target.value)}/></label>
          <datalist id="scanTerms">{Array.from(new Set([...metrics,"插入损耗","串扰","调谐功耗","消光比","带宽","旁瓣抑制"])).map(t => <option key={t}>{t}</option>)}</datalist>
          <label className="field">补充别名（可选）<input placeholder="多个用逗号隔开" value={aliases} onChange={e => setAliases(e.target.value)}/></label>
          <label className="field">每篇上限<select value={limit} onChange={e => setLimit(Number(e.target.value))}>
            {[3,5,10,20].map(n => <option key={n} value={n}>{n} 条</option>)}</select></label>
          <button className="primary" disabled={!metric.trim() || !papers.length}><Search/>本机检索</button>
        </fieldset>
        <label className="row tight scanAll"><input type="checkbox" disabled={busy} checked={all} onChange={e => setAll(e.target.checked)}/>
          包含其他正文版本和补充材料（默认仅查主文）</label>
      </form>
      <p className="note">内置部分光学术语中英匹配。标出的量只是同句候选，可能是目标值、对照值或测试条件。请核对原文再保存。</p>
      {error && <p role="alert" className="error">{error}</p>}
      {(searched || busy) && <div className="row wrap scanBar">
        <b className="grow">{searched} · {found.length}/{results.length} 篇命中 · {candidates.length} 条</b>
        {busy ? <><span role="status">{progress}</span><button className="border" onClick={stop}>停止排队</button></> : <>
          <small>{cfg.configured ? "确认后发送至 API" : modelHint(cfg)} · 已选 {chosen.length}/20</small>
          <button className="border" disabled={!chosen.length || chosen.length > 20} onClick={extract}><Sparkles/>AI 提取所选</button>
        </>}
      </div>}
      {results.some(r => !r.hits.length) && <details className="scanMissing"><summary>无候选的文献（{results.length - found.length}）</summary>
        {results.filter(r => !r.hits.length).map(r => <p key={r.pid}>{statuses[r.status]}{r.limited && " · 检索不完整"} · {byId.get(r.pid)?.title}</p>)}
      </details>}
      {found.map(r => <section key={r.pid} className="scanGroup">
        <h3>{byId.get(r.pid)?.title}</h3>
        {r.limited && <small>候选达到上限或部分页面未能读取，结果不完整。</small>}
        {r.hits.map(h => {
          const doc = byId.get(r.pid)?.docs.find(d => d.id === h.doc);
          const saved = cards.some(c => c.doc === h.doc && c.page === h.page && c.block === h.block && c.metric === searched && c.quote === h.quote);
          const suggestion = suggestions[h.source];
          const checked = selected.includes(h.source);
          function open(value = "", condition = "") {
            setReview({ anchor: anchor(r.pid, h), source: h.source, value, condition });
          }
          return <article key={h.source} className="scanHit evidenceItem">
            <div className="row wrap tight">
              <label className="row tight grow"><input type="checkbox" checked={checked} disabled={busy || (!checked && chosen.length >= 20)}
                onChange={() => setSelected(checked ? selected.filter(s => s !== h.source) : [...selected,h.source])}/>
                <span>{doc ? editionName(doc) : "附件已变化"} · {h.page ? `第 ${h.page} 页` : h.block}</span></label>
              {saved && <small className="tag green">已入库</small>}
              <a className="button link" href={`#/evidence-source/${h.source}`} target="_blank" rel="noreferrer">核对原文<ArrowUpRight/></a>
            </div>
            <blockquote>{h.quote}</blockquote>
            {h.clipped && <small>仅显示部分原句，点「核对原文」查看上下文。</small>}
            {!!h.targets.length && <p>目标值（不预填）：{h.targets.join("、")}</p>}
            <div className="row wrap tight">
              {h.quantities.map(v => <button key={v} className="tag" disabled={busy} title="用该数值打开审核表单" onClick={() => open(v)}>{v}</button>)}
              <span className="grow"/><button className="border" disabled={busy} onClick={() => open()}>审核入库</button>
            </div>
            {typeof suggestion === "string" ? <p className="error">{suggestion}</p> : suggestion &&
              <div className="scanSuggestion evidenceHint row wrap tight"><span className="grow">AI 建议 · 结果：{suggestion.value}{suggestion.condition && ` · 条件：${suggestion.condition}`}</span>
                <button className="link" disabled={busy} onClick={() => open(suggestion.value, suggestion.condition)}>核对建议</button></div>}
          </article>;
        })}
      </section>)}
    </div>
  </Modal>;
}
