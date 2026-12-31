import { useEffect, useState, type FormEvent } from "react";
import { ArrowUpRight, Download, PenLine, Sparkles, Trash2, X } from "lucide-react";
import { api, Busy, download, fail, Modal, modelHint, modelTarget, useDesk, type Paper, type PdfBox } from "./core";
import { editionName } from "./Editions";
import EvidenceScan from "./EvidenceScan";
import ComparisonPlans, { type Plan } from "./ComparisonPlans";
import "./evidence.css";

export type Anchor = {
  pid: string; doc: string; page: number | null; block: string;
  offset?: number;
  side: "en" | "zh"; quote: string; region: PdfBox | null;
};
type Observation = { metric: string; value: string; method: string; condition: string; note: string };
export type Card = Anchor & Observation & { id: string; rev: number };
const methods = ["未分类", "实验", "仿真", "理论"];
const examples = ["插入损耗", "串扰", "调谐功耗", "矩阵规模", "制造工艺", "校准方法", "研究结论"];
const link = (card: Card) => `#/evidence/${card.id}`;

function sourceName(paper: Paper, a: Anchor) {
  const doc = paper.docs.find(d => d.id === a.doc);
  const where = a.page ? `第 ${a.page} 页` : `${a.side === "zh" ? "译文快照" : "原文"} · ${a.block}`;
  return `${doc ? editionName(doc) : "来源已变更"} · ${where}`;
}

export function Editor({ anchor, card, metrics, close, saved, review }: {
  anchor: Anchor; card?: Card; metrics: string[];
  review?: Pick<Observation, "metric" | "value" | "condition">;
  close: () => void; saved: (card: Card) => void;
}) {
  const { papers, cfg } = useDesk();
  const paper = papers.find(p => p.id === anchor.pid)!;
  const baseline = { metric: card?.metric || "", value: card?.value || "",
    condition: card?.condition || "", method: card?.method || methods[0], note: card?.note || "", ...review };
  const [fields, setFields] = useState<Observation>(baseline);
  const [pending, wait] = useState(""), [error, warn] = useState("");
  const [suggestion, suggest] = useState<Pick<Observation, "value" | "condition">>();
  const dirty = Object.entries(fields).some(([key, value]) => value !== baseline[key as keyof Observation]);
  function cancel() {
    if (pending !== "保存" && (!dirty || confirm("放弃未保存的证据卡修改？"))) close();
  }
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (pending || !fields.metric.trim()) return;
    wait("保存"); warn("");
    try {
      saved(card ? await api<Card>(`evidence/${card.id}`, { ...fields, rev: card.rev }, "PATCH")
        : await api<Card>(review ? "evidence/review" : "evidence", { ...anchor, ...fields }));
    } catch (e) { warn(fail(e)); }
    finally { wait(""); }
  }
  async function extract() {
    if (pending || !fields.metric.trim()) return;
    if (!cfg.configured) return warn(modelHint(cfg));
    if (!confirm(`将下列指标和选文发送到 ${cfg.base}（${cfg.model}）？不会发送全文、批注或其他卡片。\n\n${fields.metric}\n${anchor.quote}`)) return;
    wait("提取"); warn(""); suggest(undefined);
    try {
      suggest(await api("evidence/suggest", { ...anchor, metric: fields.metric,
        ...modelTarget(cfg) }));
    } catch (e) { warn(fail(e)); }
    finally { wait(""); }
  }
  return <Modal title={card ? "编辑证据卡" : review ? "审核候选证据" : "新建证据卡"} close={cancel}>
    <form className="evidenceEditor" onSubmit={submit}>
      <b>{paper.title}</b>
      <small>{sourceName(paper, anchor)}</small>
      {anchor.quote ? <blockquote>{anchor.quote}</blockquote> : card ?
        <img src={`/api/evidence/${card.id}/image`} alt="框选原图"/> :
        <p className="note">只保存框选位置。可随时从原版 PDF 查看图表或公式。</p>}
      <fieldset className="grid" disabled={!!pending}>
        <label className="field">指标 / 主题
          <input autoFocus required maxLength={80} list="metricNames" placeholder="例如 插入损耗" value={fields.metric}
            onChange={e => { setFields({ ...fields, metric: e.target.value }); suggest(undefined); }}/>
        </label>
        <datalist id="metricNames">{Array.from(new Set([...metrics, ...examples])).map(s => <option key={s}>{s}</option>)}</datalist>
        <label className="field">研究方式<select value={fields.method} onChange={e => setFields({ ...fields, method: e.target.value })}>
          {methods.map(s => <option key={s}>{s}</option>)}</select></label>
        <label className="field full">数值或结论<input maxLength={300} placeholder="保留正负号和单位；未报告可留空" value={fields.value}
          onChange={e => setFields({ ...fields, value: e.target.value })}/></label>
        <label className="field full">条件<input maxLength={500} placeholder="波长、温度、工艺或测试条件" value={fields.condition}
          onChange={e => setFields({ ...fields, condition: e.target.value })}/></label>
        {anchor.quote && !card && <div className="row full wrap tight">
          <button type="button" className="link" disabled={!fields.metric.trim()} onClick={extract}>
            <Sparkles/>{pending === "提取" ? "提取中…" : "AI 提取建议"}</button>
          <small>{cfg.configured ? "确认后仅发送指标和选文" : modelHint(cfg)}</small>
        </div>}
        {suggestion && <div className="full evidenceHint">
          <b>{suggestion.value}</b> {suggestion.condition}
          <p>请核对指标、单位和条件。采用后仍需手动保存。</p>
          <button type="button" className="border" onClick={() => {
            setFields({ ...fields, value: suggestion.value, condition: suggestion.condition || fields.condition });
            suggest(undefined);
          }}>采用建议</button>
        </div>}
        <label className="field full">研究笔记<textarea rows={3} maxLength={5000} value={fields.note} placeholder="记录自己的解释或待核实之处"
          onChange={e => setFields({ ...fields, note: e.target.value })}/></label>
      </fieldset>
      {error && <p role="alert" className="error">{error}</p>}
      <div className="foot row end"><button type="button" onClick={cancel}>取消</button>
        <button className="primary" disabled={!!pending || !fields.metric.trim()}>保存证据卡</button></div>
    </form>
  </Modal>;
}

function Matrix({ papers, cards, metrics }: { papers: Paper[]; cards: Card[]; metrics: string[] }) {
  const grouped = new Map<string, Card[]>();
  for (const c of cards) {
    const key = c.pid + ":" + c.metric;
    if (!grouped.has(key)) grouped.set(key, []);
    grouped.get(key)!.push(c);
  }
  return <div className="evidenceMatrix scroll">
    <table aria-label="多篇论文参数对比">
      <thead><tr><th scope="col">文献</th>{metrics.map(k => <th scope="col" key={k}>{k}</th>)}</tr></thead>
      <tbody>{papers.map(p => <tr key={p.id}>
        <th scope="row">{p.title}<small>{[p.year, p.journal].filter(Boolean).join(" · ")}</small></th>
        {metrics.map(k => <td key={k}>{grouped.get(p.id + ":" + k)?.map(c =>
          <a key={c.id} href={link(c)} target="_blank" rel="noreferrer" title={sourceName(p,c)}>
            <b>{c.value || (c.region ? "查看选区" : "查看摘录")}</b><ArrowUpRight/>
            <small>{[c.method, c.condition].filter(Boolean).join(" · ")}</small>
            <small>{sourceName(p,c)}</small>
          </a>)}</td>)}
      </tr>)}</tbody>
    </table>
  </div>;
}

export default function Evidence({ initial, ids, compare }: { initial?: Anchor; ids?: string[]; compare?: boolean }) {
  const { papers, projects, pop, toast } = useDesk();
  const [cards, setCards] = useState<Card[]>(), [edit, setEdit] = useState<Card>();
  const [matrix, toggle] = useState(!!compare), [busy, wait] = useState(false);
  const [q, search] = useState(""), [method, select] = useState(""), [project, scope] = useState("");
  const [extra, add] = useState<string[]>([]), [hidden, hide] = useState<string[]>([]);
  const [scanning, scan] = useState(false), [plan, setPlan] = useState<Plan>();
  const [pinned, pin] = useState<string[]>();
  const [metric, input] = useState(""), [error, warn] = useState("");
  const close = () => pop(null);
  useEffect(() => {
    let active = true;
    api<Card[]>("evidence").then(data => { if (active) setCards(data); }).catch(e => { if (active) warn(fail(e)); });
    return () => { active = false; };
  }, []);
  if (initial || edit) return <Editor anchor={initial || edit!} card={edit}
    metrics={(cards || []).map(c => c.metric)} close={initial ? close : () => setEdit(undefined)} saved={next => {
      if (initial) { close(); toast("证据卡已保存 · 在本篇证据卡中查看"); }
      else { setCards(cards?.map(c => c.id === next.id ? next : c)); setEdit(undefined); }
    }}/>;
  const byId = new Map(papers.map(p => [p.id, p]));
  const subset = pinned || ids || projects.find(g => g.id === project)?.ids;
  const allowed = new Set(subset || byId.keys());
  const term = q.trim().toLowerCase();
  const found = (cards || []).filter(c => allowed.has(c.pid) && byId.has(c.pid) && (!method || method === c.method)
    && (!term || [byId.get(c.pid)!.title, c.metric, c.quote, c.value, c.condition, c.note].join(" ").toLowerCase().includes(term)));
  const rowIds = new Set(found.map(c => c.pid));
  const rows = subset ? subset.map(id => byId.get(id)).filter((p): p is Paper => !!p) : papers.filter(p => rowIds.has(p.id));
  const metrics = Array.from(new Set([...(plan?.metrics ?? found.map(c => c.metric)), ...extra])).filter(k => !hidden.includes(k));
  const visible = found.filter(c => metrics.includes(c.metric));
  function apply(next?: Plan) {
    setPlan(next);
    if (!next?.template) pin(next?.ids);
    search(""); select(next?.method || ""); input(""); add([]); hide([]); warn("");
  }
  if (scanning) return <EvidenceScan papers={subset ? rows : papers} metrics={metrics} cards={cards || []}
    editor={Editor} back={() => scan(false)} onSave={card => {
      setCards(prev => [card, ...(prev || [])]);
      hide(prev => prev.filter(k => k !== card.metric));
      if (plan && !metrics.includes(card.metric)) add(prev => [...prev, card.metric]);
      search("");
      if (method && method !== card.method) select("");
    }}/>;
  async function remove(c: Card) {
    if (busy || !confirm(`永久删除「${c.metric}」这张证据卡？不删除附件和原文。`)) return;
    wait(true); warn("");
    try {
      await api(`evidence/${c.id}?rev=${c.rev}`, undefined, "DELETE");
      setCards(prev => prev?.filter(item => item.id !== c.id));
    } catch (e) { warn(fail(e)); }
    finally { wait(false); }
  }
  async function exportSheet() {
    wait(true); warn("");
    try {
      await download("evidence/export", { ids: rows.map(p => p.id), metrics,
        cards: Object.fromEntries(visible.map(c => [c.id, c.rev])) }, "Pixnix-论文对比.xlsx");
    } catch (e) { warn(fail(e)); }
    finally { wait(false); }
  }
  return <Modal title={ids?.length === 1 && !compare && !pinned ? "本篇证据卡" : "科研证据库"} wide close={close}>
    <div className="evidenceDesk">
      <div className="row space wrap">
        <div className="seg">{["证据列表", "参数对比"].map((name,i) => <button key={name} aria-pressed={matrix === !!i}
          className={matrix === !!i ? "active" : ""} onClick={() => toggle(!!i)}>{name}</button>)}</div>
        <small>{rows.length} 篇文献 · {matrix ? visible.length : found.length} 条证据</small>
        {matrix && <button className="border" disabled={!cards || busy || !(subset ?? papers).length}
          onClick={() => scan(true)}>批量找参数</button>}
        {matrix && <button className="primary" disabled={busy || !rows.length || !metrics.length} onClick={exportSheet}><Download/>导出 Excel</button>}
      </div>
      <div className="row wrap evidenceFilters">
        <input className="grow" aria-label="搜索证据" placeholder="搜索题名、指标、摘录或笔记" value={q} onChange={e => search(e.target.value)}/>
        {!pinned && !ids && <select aria-label="按项目筛选" value={project} onChange={e => scope(e.target.value)}>
          <option value="">全部项目</option>{projects.map(g => <option key={g.id} value={g.id}>{g.name}</option>)}
        </select>}
        <select aria-label="按研究方式筛选" value={method} onChange={e => select(e.target.value)}>
          <option value="">全部研究方式</option>{methods.map(m => <option key={m}>{m}</option>)}
        </select>
      </div>
      {error && <p role="alert" className="error">{error}</p>}
      {!cards && !error && <Busy/>}
      {cards && (matrix ? <>
        <ComparisonPlans current={plan} ids={rows.map(p => p.id)} metrics={metrics} method={method} apply={apply}/>
        {pinned && <small>已固定 {rows.length} 篇文献 · 选择「当前范围 · 自动列」恢复原范围</small>}
        <form className="row wrap tight evidenceMetrics" onSubmit={e => {
          e.preventDefault(); const k = metric.trim(); if (!k) return;
          if (!extra.includes(k)) add([...extra, k]);
          hide(hidden.filter(s => s !== k)); input("");
        }}>
          {metrics.map(k => <button type="button" className="tag" key={k} title={`隐藏指标 ${k}`} onClick={() => hide([...hidden, k])}>{k}<X/></button>)}
          <input aria-label="新增对比指标" maxLength={80} placeholder="输入指标后回车" value={metric} onChange={e => input(e.target.value)}/>
          <button className="link" disabled={!metric.trim()}>添加列</button>
          {!!hidden.length && <button type="button" onClick={() => hide([])}>显示全部列</button>}
        </form>
        <p className="note">空白表示没有匹配的证据，不代表 0。点击记录可在新标签页核对出处。请先核对单位与测试条件。</p>
        <Matrix papers={rows} cards={visible} metrics={metrics}/>
      </> : <div className="evidenceList">
        {found.map(c => {
          const p = byId.get(c.pid)!;
          return <article className="evidenceItem" key={c.id}>
            <div className="row wrap tight"><span className={'tag ' + (c.method === '实验' ? 'green' : '')}>{c.method}</span>
              <strong className="grow">{c.metric}{c.value && ` · ${c.value}`}</strong>
              <button title="编辑证据卡" disabled={busy} onClick={() => {warn(""); setEdit(c);}}><PenLine/></button>
              <button title="删除证据卡" disabled={busy} onClick={() => remove(c)}><Trash2/></button>
            </div>
            {c.condition && <p>条件：{c.condition}</p>}
            {c.region ? <img loading="lazy" src={`/api/evidence/${c.id}/image`} alt="框选原图"/> : <blockquote>{c.quote}</blockquote>}
            {c.note && <p className="evidenceNote">{c.note}</p>}
            <div className="row"><div className="grow">{p.title}<small>{sourceName(p,c)}</small></div>
              <a className="button link" href={link(c)} target="_blank" rel="noreferrer">回到原文<ArrowUpRight/></a>
            </div>
          </article>;
        })}
      </div>)}
      {cards && !found.length && <p className="note">{term || method ? "没有匹配的证据卡。" :
        "在阅读器中选中文字，点「证据」；也可用「框选提问」圈出图表，点「存证据」。相同指标会自动归入同一列。"}</p>}
    </div>
  </Modal>;
}
