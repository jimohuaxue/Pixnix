import { useEffect, useRef, useState } from "react";
import { ArrowRight, Check, RotateCcw } from "lucide-react";
import { api, fail, Modal, modelHint, modelTarget, useDesk, type Paper } from "./core";
import "./library-ai.css";

type Fields = { tags: string[]; collection: string };
type Suggestion = Fields & { id: string; title: string; before: Fields; reason: string };
type Result = { ticket: string; suggestions: Suggestion[] };
type Review = Suggestion & { ticket: string; add: boolean; move: boolean };
type Receipt = { batch: string; count: number };
type Stage = "setup" | "preview" | "running" | "review" | "done";
const batchSize = 16;
const instructions = ["按研究主题归类，标签标出具体方法或对象。", "按理论、实验、仿真或综述分类，无法判断的跳过。", "按图书题材分类，标签标出作品主题。"];

function entry({ id, title, journal, year, itemType }: Paper) {
  return { id, title, journal, year, itemType };
}

export default function LibraryAI({ rows, picked, close }: { rows: Paper[]; picked: Paper[]; close: () => void }) {
  const { papers, refresh, cfg, pop } = useDesk();
  const [scope, setScope] = useState(picked.length ? "picked" : rows.length !== papers.length ? "rows" : "all");
  const [missing, setMissing] = useState(false);
  const [instruction, setInstruction] = useState(instructions[0]);
  const [step, setStep] = useState<Stage>("setup");
  const [preview, setPreview] = useState<ReturnType<typeof entry>[]>([]);
  const [batch, setBatch] = useState(0);
  const [results, setResults] = useState<Review[]>([]);
  const [analyzed, setAnalyzed] = useState(0);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [receipt, setReceipt] = useState<Receipt>();
  const [stopping, setStopping] = useState(false);
  const stop = useRef(false);
  useEffect(() => () => { stop.current = true; }, []);

  const source = scope === "all" ? papers : scope === "picked" ? picked : rows;
  const selection = missing ? source.filter(p => !p.collection || !p.tags.length) : source;
  const batches = Math.ceil(preview.length / batchSize);
  const selected = results.filter(r => r.add || r.move);
  function reset() {
    setStep("setup"); setError(""); setBatch(0); setAnalyzed(0); setResults([]); setPreview([]);
  }
  function cancel() {
    if (saving) return;
    if (step === "running") { stop.current = true; setStopping(true); }
    else close();
  }
  async function run() {
    stop.current = false;
    setStep("running"); setStopping(false); setAnalyzed(0); setResults([]); setBatch(0);
    const target = modelTarget(cfg);
    try {
      for (let i = 0; i < batches && !stop.current; i++) {
        setBatch(i);
        const entries = preview.slice(i * batchSize, (i + 1) * batchSize);
        const result = await api<Result>("library-ai/suggest", { ...target, instruction, entries, confirmed: true });
        const next = result.suggestions.map(s => ({ ...s, ticket: result.ticket, add: false, move: false }));
        setResults(old => [...old, ...next]);
        setAnalyzed(n => n + entries.length);
      }
    } catch (e) { setError(fail(e)); }
    finally { setStep("review"); }
  }
  async function save() {
    if (saving || !selected.length) return;
    setSaving(true); setError("");
    try {
      const choices = selected.map(({ id, ticket, add, move }) => ({ id, ticket, tags: add, collection: move }));
      const saved = await api<Receipt>("library-ai/apply", { choices, confirmed: true });
      setReceipt(saved); setStep("done");
      await refresh();
    } catch (e) { setError(fail(e)); }
    finally { setSaving(false); }
  }
  async function undo() {
    if (!receipt || saving) return;
    setSaving(true); setError("");
    try {
      const restored = await api<{count: number}>("library-ai/undo/" + receipt.batch, {});
      setReceipt({ batch: "", count: restored.count });
      await refresh();
    } catch (e) { setError(fail(e)); }
    finally { setSaving(false); }
  }
  function update(id: string, change: Partial<Pick<Review, "add" | "move">>) {
    setResults(old => old.map(s => s.id === id ? { ...s, ...change } : s));
  }
  return <Modal title="AI 管理文献库" wide close={cancel}>
    <div className="libraryAI stack">
      {error && <p className="error" role="alert">{error}</p>}
      {step === "setup" ? <>
        <div className="aiScope row space wrap">
          <label>整理范围
            <select aria-label="整理范围" value={scope} onChange={e => setScope(e.target.value)}>
              <option value="all">整个文献库 · {papers.length} 项</option>
              <option value="rows">当前筛选 · {rows.length} 项</option>
              <option value="picked" disabled={!picked.length}>已勾选 · {picked.length} 项</option>
            </select>
          </label>
          <label className="row"><input type="checkbox" checked={missing} onChange={e => setMissing(e.target.checked)} />仅整理缺分类或标签的条目</label>
        </div>
        <p className="note">{source.filter(p => !p.collection).length} 项未分类，{source.filter(p => !p.tags.length).length} 项没有标签。AI 只建议分类和新增标签，不改题录，不删除或合并条目。</p>
        <label className="field">整理要求
          <textarea rows={3} maxLength={500} value={instruction} onChange={e => setInstruction(e.target.value)} />
        </label>
        <div className="row wrap aiPresets">
          {["研究主题", "研究方法", "图书题材"].map((label, i) => <button key={label} className={instruction === instructions[i] ? "active" : "border"} onClick={() => setInstruction(instructions[i])}>{label}</button>)}
        </div>
        {!cfg.configured && <div className="row wrap"><span>{modelHint(cfg)}</span>{!cfg.shared && <button className="link" onClick={() => { close(); pop({ kind: "settings" }); }}>配置 API</button>}</div>}
        {selection.length > 8192 && <p role="alert">一次最多整理 8192 项，请先按项目或分类筛选。</p>}
        <div className="row wrap space foot">
          <small>{selection.length ? `共 ${selection.length} 项 · 预计 ${Math.ceil(selection.length / batchSize)} 次模型请求` : "当前范围没有待整理条目"}</small>
          <button className="primary" disabled={!selection.length || selection.length > 8192 || !instruction.trim() || !cfg.configured}
            onClick={() => { setPreview(selection.map(entry)); setStep("preview"); }}>预览发送内容<ArrowRight/></button>
        </div>
      </> : step === "preview" ? <>
        <p>将向 <strong>{cfg.model}</strong> 发送 {preview.length} 项，分 {batches} 批。服务商可能按用量收费。</p>
        <small>{cfg.base}</small>
        <p className="aiPrompt">{instruction}</p>
        <p className="note">每批只发送上面的要求和下列编号、题名、出版物、年份、类型。不会发送作者、摘要、文件、批注、原分类或已有标签。</p>
        <div className="aiList scroll" key={batch}>
          {preview.slice(batch * batchSize, (batch + 1) * batchSize).map((p, i) => <div className="aiSource" key={p.id}>
            <small>{i + 1}</small><div><b>{p.title}</b><small>{[p.journal, p.year, p.itemType].filter(Boolean).join(" · ")}</small></div>
          </div>)}
        </div>
        {batches > 1 && <div className="row space"><button disabled={!batch} onClick={() => setBatch(batch - 1)}>上一批</button><small>第 {batch + 1} / {batches} 批</small><button disabled={batch + 1 >= batches} onClick={() => setBatch(batch + 1)}>下一批</button></div>}
        <div className="row end wrap foot"><button onClick={reset}>取消发送</button><button className="primary" onClick={run}>确认发送</button></div>
      </> : step === "running" ? <>
        <p role="status">正在分析第 {batch + 1} / {batches} 批 · 已完成 {analyzed} / {preview.length} 项</p>
        <progress value={analyzed} max={preview.length}/>
        <div className="row space wrap"><small>当前请求已发出，停止后仍可审核已返回的建议。</small><button className="border" disabled={stopping} onClick={cancel}>{stopping ? "等待本批结束…" : "停止后续批次"}</button></div>
      </> : step === "review" ? <>
        <p role="status">已分析 {analyzed} / {preview.length} 项，{results.length} 项有建议。{analyzed < preview.length ? "剩余条目未完成。" : ""}尚未修改文献库。</p>
        {!!results.length && <>
          <div className="row wrap aiPresets">
            <button className="border" onClick={() => setResults(results.map(r => ({ ...r, add: !!r.tags.length })))}>全选新标签</button>
            <button className="border" onClick={() => setResults(results.map(r => ({ ...r, move: !!r.collection && !r.before.collection })))}>仅填空分类</button>
            <button onClick={() => setResults(results.map(r => ({ ...r, add: false, move: false })))}>清空勾选</button>
          </div>
          <div className="aiList scroll" role="region" aria-label="滚动查看全部建议" tabIndex={0}>
            {results.map(r => <section key={r.id}>
              <b>{r.title}</b><small>{r.reason}</small>
              {!!r.tags.length && <label><input type="checkbox" aria-label={"采用标签 " + r.title} checked={r.add} onChange={e => update(r.id, {add:e.target.checked})}/><span>追加标签</span><strong>{r.tags.map(t => "#"+t).join("  ")}</strong></label>}
              {!!r.collection && <label><input type="checkbox" aria-label={"采用分类 " + r.title} checked={r.move} onChange={e => update(r.id, {move:e.target.checked})}/><span>调整分类</span><span>{r.before.collection || "未分类"} → <strong>{r.collection}</strong></span></label>}
            </section>)}
          </div>
        </>}
        <div className="row space wrap foot">
          <button disabled={saving} onClick={reset}>返回选范围</button>
          <button className="primary aiApply" disabled={!selected.length || saving} onClick={save}><Check/>更新 {selected.length} 个条目</button>
        </div>
      </> : receipt && <>
        <p role="status">{receipt.batch ? `已整理 ${receipt.count} 项。也可在「整理记录」中逐条撤销。` : `已撤销 ${receipt.count} 项。`}</p>
        <div className="row wrap end foot">
          {receipt.batch && <button disabled={saving} onClick={undo}><RotateCcw/>撤销本次整理</button>}
          <button className="primary" disabled={saving} onClick={close}>完成</button>
        </div>
      </>}
    </div>
  </Modal>;
}
