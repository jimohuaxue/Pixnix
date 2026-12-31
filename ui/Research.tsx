import { useEffect, useRef, useState, type FormEvent } from "react";
import { Search } from "lucide-react";
import { api, Busy, fail, Modal, modelHint, modelTarget, useDesk } from "./core";
import { editionName } from "./Editions";
import type { Card } from "./Evidence";
import ResearchMap from "./ResearchMap";
import PaperAtlas from "./PaperAtlas";
import ResearchNotes, { passage, type Draft, type Excerpt } from "./ResearchNotes";
import "./research.css";

type Hit = Pick<Excerpt, "doc" | "page" | "block" | "quote"> & { source: string };
type Result = { pid: string; hits: Hit[]; status: string; limited: boolean };
type Answer = { text: string; omitted: number; fallback: boolean };
type Task = "ask" | "review";
const tabs = ["联合问答", "论文地图", "引用图谱", "差异复核", "研究笔记"] as const;
const same = (a: Excerpt, b: Excerpt) => a.doc === b.doc && a.page === b.page && a.block === b.block && a.quote === b.quote;

export default function Research({ids, project, atlas}: {ids?: string[]; project?: string; atlas?: boolean}) {
  const { papers, projects, cfg, pop } = useDesk();
  const [tab, select] = useState<typeof tabs[number]>(atlas ? "论文地图" : tabs[0]);
  const [mapOpen, keepMap] = useState(!!atlas);
  const [scope, setScope] = useState(ids ? "selected" : project || "");
  const [cards, setCards] = useState<Card[]>([]), [loadError, problem] = useState("");
  const [keyword, type] = useState(""), [question, ask] = useState("");
  const [results, show] = useState<Result[]>([]), [searched, setSearched] = useState("");
  const [sources, choose] = useState<Excerpt[]>([]), [busy, wait] = useState("");
  const [error, warn] = useState(""), [confirmTask, preview] = useState<Task>();
  const [draft, setDraft] = useState<Draft>(), [dirty, flag] = useState(false), [info, inform] = useState("");
  const serial = useRef(0);
  useEffect(() => {
    let active = true;
    api<Card[]>("evidence").then(data => {if (active) setCards(data);}).catch(e => {if (active) problem(fail(e));});
    return () => {active = false; serial.current++;};
  }, []);
  const group = projects.find(p => p.id === scope);
  const allowed = new Set(scope === "selected" ? ids : scope ? group?.ids || [] : papers.map(p => p.id));
  const rows = papers.filter(p => allowed.has(p.id));
  const byId = new Map(rows.map(p => [p.id, p]));
  const full = rows.filter(p => p.docs.some(d => d.part === "main")).length;
  const evidence = cards.filter(c => allowed.has(c.pid) && c.side === "en" && c.quote && !c.region && c.quote.length <= 1600 &&
    byId.get(c.pid)?.docs.some(d => d.id === c.doc && d.part !== "abstract"));
  const frozen = !!busy || !!confirmTask;
  const paperCount = new Set(sources.map(s => s.pid)).size;
  function close() {
    if (confirmTask) { preview(undefined); return; }
    if (busy && tab === "研究笔记") return;
    if (dirty && !confirm("放弃未保存的笔记？")) return;
    if (busy && !confirm("离开工作台？已提交的请求无法撤回，返回内容将被忽略。")) return;
    serial.current++; pop(null);
  }
  function reset(next: string) {
    if (sources.length && !confirm("更改研究范围会清空已勾选的原文，不影响笔记。继续？")) return;
    keepMap(tab === "论文地图");
    setScope(next); choose([]); show([]); setSearched(""); warn("");
  }
  function fromMap(prompt:string, excerpts:Excerpt[]) {
    if ((sources.length || (question.trim() && prompt !== question)) &&
        !confirm("用地图问题和所勾选的原文替换当前问答选区？已存笔记和草稿不受影响。")) return;
    choose(excerpts); ask(prompt); warn(""); select("联合问答");
  }
  function edit(next?: Draft) {
    setDraft(next); flag(false); inform("");
  }
  function begin(text: string, status: string) {
    setDraft({ title: question.trim().slice(0,160) || searched || "研究笔记", text, sources });
    flag(true); inform(status); select("研究笔记");
  }
  function canReplace() { return !dirty || confirm("当前草稿尚未保存。确认用新内容替换？"); }
  async function find(e: FormEvent) {
    e.preventDefault();
    if (frozen || !keyword.trim()) return;
    const terms = keyword.split(/[,，;；]/).map(s => s.trim()).filter(Boolean);
    if (!terms.length || terms.length > 13 || terms.some(t => t.length > 80)) return warn("请输入一个关键词和最多 12 个别名，每个不超过 80 字。");
    show([]); warn(""); setSearched(keyword.trim());
    const run = ++serial.current;
    try {
      for (let i = 0; i < rows.length; i += 5) {
        wait(`检索原文 ${i} / ${rows.length}`);
        const batch = await api<Result[]>("evidence/scan", {ids: rows.slice(i,i+5).map(p => p.id), metric: terms[0], aliases: terms.slice(1), limit: 5});
        if (run !== serial.current) return;
        show(prev => [...prev, ...batch]);
      }
    } catch (e) { if (run === serial.current) warn(fail(e)); }
    finally { if (run === serial.current) wait(""); }
  }
  async function generate(task: Task) {
    if (busy || !sources.length || !question.trim()) return;
    if (!confirmTask && !canReplace()) return;
    if (!cfg.configured) return warn(modelHint(cfg));
    if (!confirmTask) { preview(task); return; }
    const run = ++serial.current;
    preview(undefined); warn(""); wait("正在生成并核对来源编号…");
    try {
      const result = await api<Answer>("research/answer", { ...modelTarget(cfg),
        task, question: question.trim(), sources: sources.map(passage) });
      if (run !== serial.current) return;
      const info = result.fallback ? "模型没有返回足够的可定位内容。以下仅为原文摘录，不是 AI 结论。" :
        `${cfg.active} · ${task === "ask" ? "回答" : "综述初稿"}，请核对论点与原文。${result.omitted ? `已过滤 ${result.omitted} 行无法核对的内容。` : ""}`;
      begin(result.text, info);
    } catch (e) { if (run === serial.current) warn(fail(e)); }
    finally { if (run === serial.current) wait(""); }
  }
  function hit(s: Excerpt, extra = "") {
    const p = byId.get(s.pid), d = p?.docs.find(d => d.id === s.doc);
    const index = sources.findIndex(x => same(x,s));
    return <article className="studyHit" key={s.link}>
      <label className="row tight"><input type="checkbox" checked={index >= 0} disabled={frozen || (index < 0 && sources.length >= 12)}
        onChange={() => choose(index < 0 ? [...sources,s] : sources.filter((_,i) => i !== index))}/>
        <strong>{index >= 0 && `[S${index+1}] `}{p?.title}</strong></label>
      <blockquote>{s.quote}</blockquote>
      <div className="row wrap tight"><small className="grow">{d && editionName(d)} · {s.page ? `PDF 第 ${s.page} 页` : s.block}{extra}</small>
        <a href={s.link} target="_blank" rel="noreferrer">核对原文 ↗</a></div>
    </article>;
  }
  const found = results.filter(r => r.hits.length);
  return <Modal title={tab === "论文地图" ? "论文地图" : "多文献研究工作台"} wide close={close}>
    <div className="researchDesk">
      <div className="row wrap studyToolbar">
        <div className="seg">{tabs.map(t => <button key={t} className={t === tab ? "active" : ""} disabled={frozen}
          aria-pressed={t === tab} onClick={() => {if (t === "论文地图") keepMap(true); select(t); warn("");}}>{t}</button>)}</div>
        {tab !== "研究笔记" && <select disabled={frozen} value={scope} aria-label="研究范围" onChange={e => reset(e.target.value)}>
          {ids && <option value="selected">已勾选 · {ids.length} 篇</option>}
          <option value="">全库 · {papers.length} 篇</option>
          {projects.map(g => <option key={g.id} value={g.id}>{g.name} · {g.ids.length} 篇</option>)}
        </select>}
      </div>
      {loadError && <p className="error">{loadError}</p>}
      {error && <p role="alert" className="error">{error}</p>}
      {busy && <div className="row wrap"><Busy text={busy}/>{tab === "联合问答" && <button className="link" onClick={() => {
        serial.current++; wait(""); warn("已停止等待。已发出的请求无法撤回，不会自动保存。");
      }}>停止等待</button>}</div>}
      {mapOpen && <div hidden={tab !== "论文地图"}><PaperAtlas key={scope} papers={rows} transfer={fromMap}/></div>}
      {tab === "论文地图" ? null : tab === "研究笔记" ? <ResearchNotes draft={draft} info={info} dirty={dirty} busy={!!busy} setBusy={wait}
        change={next => {setDraft(next); flag(true);}} replace={edit}/> : tab !== "联合问答" ?
        <ResearchMap key={scope} papers={rows} cards={cards} differences={tab === "差异复核"}/> : confirmTask ?
        <div className="studyConfirm">
          <h3>核对发送内容</h3>
          <p>{cfg.base} · {cfg.model}</p><p>仅发送以下问题、原文及编号和任务指令。不发送 PDF、笔记、题名字段或未选段落。</p>
          <b>{question}</b>
          <div className="scroll">{sources.map((s,i) => <blockquote key={s.link}>[S{i+1}] {s.quote}</blockquote>)}</div>
          <div className="row end"><button onClick={() => preview(undefined)}>取消发送</button>
            <button className="primary" onClick={() => generate(confirmTask)}>确认发送</button></div>
        </div> : <div className="studySplit">
          <section>
            <form className="row wrap tight" onSubmit={find}>
              <input className="grow" aria-label="检索关键词" value={keyword} disabled={frozen} placeholder="如 插入损耗, IL" onChange={e => type(e.target.value)}/>
              <button className="border" disabled={frozen || !keyword.trim() || !rows.length}><Search/>查找原文</button>
            </form>
            <p className="note">主文 {full} 篇 · 缺正文 {rows.length-full} 篇 · 每篇最多 5 段。逗号分词，仅查本机文字，不发送给模型。</p>
            <div className="studyResults scroll">
              {!!evidence.length && <details><summary>从证据卡选原文（{evidence.length}）</summary>
                {evidence.map(c => hit({...c,link:`#/evidence/${c.id}`},` · ${c.metric} / ${c.method}`))}</details>}
              {!searched ? <p>检索一个或多个关键词，勾选有用的原文。换词检索时保留已选内容。</p> : <>
                <b>「{searched}」 · {found.length} / {results.length} 篇命中</b>
                {results.some(r => r.limited) && <p className="note">部分文献已达上限或读取不完整。</p>}
                {found.flatMap(r => r.hits.map(h => hit({...h,pid:r.pid,link:`#/evidence-source/${h.source}`})))}
                {!found.length && !busy && <p>没有找到匹配原文。可尝试英文别名，或添加带文字层的主文。</p>}
              </>}
            </div>
          </section>
          <section className="studyCompose">
            <div className="row space"><b>已选 {sources.length} / 12 段 · {paperCount} 篇</b>
              <button className="link" disabled={!sources.length || frozen} onClick={() => choose([])}>清空</button></div>
            <div className="studySources scroll">
              {sources.map((s,i) => <div className="row tight" key={s.link}>
                <a href={s.link} target="_blank" rel="noreferrer" className="grow" title={`${byId.get(s.pid)?.title} · ${s.quote}`}>[S{i+1}] {byId.get(s.pid)?.title} · {s.page ? `第 ${s.page} 页` : s.block}</a>
                <button aria-label={`移除来源 S${i+1}`} disabled={frozen} onClick={() => choose(sources.filter((_,j) => j !== i))}>×</button>
              </div>)}
            </div>
            <label className="field">研究问题<textarea rows={4} maxLength={1200} value={question} disabled={frozen}
              placeholder="例如：哪些数据是实测，哪些是仿真？这些损耗能直接比较吗？" onChange={e => ask(e.target.value)}/></label>
            <p className="note">{cfg.configured ? `${cfg.active} · 发送前逐段预览。` : modelHint(cfg)}仅使用勾选原文。综述至少选两篇。请自行核对推论。</p>
            <div className="row wrap tight">
              <button className="primary" onClick={() => generate("ask")} disabled={frozen || !question.trim() || !sources.length}>按来源回答</button>
              <button className="border" onClick={() => generate("review")} disabled={frozen || !question.trim() || paperCount < 2}>生成综述初稿</button>
              <button className="link" disabled={frozen || !sources.length} onClick={() => {
                if (canReplace()) begin(sources.map((_,i) => `[S${i+1}] `).join("\n"), "手写笔记 · 没有调用模型");
              }}>手写笔记</button>
            </div>
          </section>
        </div>}
    </div>
  </Modal>;
}
