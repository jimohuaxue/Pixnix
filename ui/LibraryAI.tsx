import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { ArrowUp, Check, MessageSquarePlus, Plus, RotateCcw } from "lucide-react";
import { api, fail, Modal, modelHint, modelTarget, onShelf, useDesk, type Paper } from "./core";
import "./library-ai.css";

type Fields = { tags: string[]; collection: string };
type Suggestion = Fields & { id: string; title: string; before: Fields; reason: string };
type Result = { answer: string; ticket: string; suggestions: Suggestion[] };
type Review = Suggestion & { ticket: string; add: boolean; move: boolean };
type Receipt = { batch: string; count: number };
type Turn = { question: string; answers: string[]; context: string; count: number; proposals: Review[]; summaries: string[]; receipt?: Receipt };
type Scope = "all" | "rows" | "picked";
type Range = { rows?: string[]; picked?: string[] };
const launch = createContext<(range: Range) => void>(()=>{});
const batchSize = 16;
const examples = ["哪些文献适合入门？", "按主题建议一级分类，不加标签。", "为每篇推荐一个标签。"];

export function LibraryChatButton({rows, picked}: {rows?: Paper[]; picked?: Paper[]}) {
  const open = useContext(launch);
  return <button className="libraryChatButton" aria-label="文献库对话" title="文献库对话" onClick={()=>open({
    rows:rows?.map(p=>p.id), picked:picked?.map(p=>p.id),
  })}><MessageSquarePlus/><span className="notphone">AI 对话</span></button>;
}

// Keep the thread in this app window, not in a particular document or on disk.
export function LibraryChatProvider({children, active}: {children: ReactNode; active: boolean}) {
  const [range, open] = useState<Range>();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState("");
  useEffect(()=>{ if (!active) open(undefined); }, [active]);
  return <launch.Provider value={open}>
    {children}
    {active && range && <LibraryChat range={range} close={()=>open(undefined)} turns={turns} setTurns={setTurns}
      draft={draft} setDraft={setDraft}/>}
  </launch.Provider>;
}

function entry({id, title, journal, year, itemType}: Paper) {
  return {id,title,journal,year,itemType};
}
type Preview = {
  question:string; target:ReturnType<typeof modelTarget>; context:string;
  batches: {entries:ReturnType<typeof entry>[]; history:{question:string; answer:string}[]}[];
};

function LibraryChat({range, close, turns, setTurns, draft, setDraft}: {
  range:Range; close:()=>void; turns:Turn[]; setTurns:(t:Turn[])=>void;
  draft:string; setDraft:(s:string)=>void;
}) {
  const {papers, refresh, cfg, pop} = useDesk();
  const library = papers.filter(p=>!onShelf(p));
  const byId = new Map(library.map(p=>[p.id,p]));
  const subset = (ids:string[]=[]) => ids.flatMap(id=>byId.get(id) || []);
  const rows = subset(range.rows), picked = subset(range.picked);
  const [scope, setScope] = useState<Scope>(range.picked?.length ? "picked" : range.rows && rows.length !== library.length ? "rows" : "all");
  const [missing, setMissing] = useState(false);
  const [preview, setPreview] = useState<Preview>();
  const [batch, setBatch] = useState(0);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [running, setRunning] = useState(false);
  const [stopping, setStopping] = useState(false);
  const stop = useRef(false);
  const mounted = useRef(true);
  const log = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const source = scope === "all" ? library : scope === "picked" ? picked : rows;
  const selection = missing ? source.filter(p=>!p.collection || !p.tags.length) : source;
  const busy = running || saving;
  const last = turns.at(-1);
  const selected = last?.proposals.filter(r=>r.add || r.move) || [];
  const current = preview?.batches[batch];
  const allowed = !!draft.trim() && selection.length>0 && selection.length<=8192 && cfg.configured && !busy;
  useEffect(()=>{
    mounted.current=true;
    return ()=>{stop.current=true;mounted.current=false;};
  },[]);
  useEffect(()=>{
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
    if (!busy && !preview) input.current?.focus();
  },[turns.length, preview, busy]);

  function cancel() {
    if (saving) return;
    if (running) {stop.current=true; setStopping(true);}
    else if (preview) setPreview(undefined);
    else close();
  }
  function prepare() {
    if (!allowed) return;
    const target = modelTarget(cfg);
    // Keep the same local numbering between turns. Never send an old answer
    // about a different selection, provider or batch to the current one.
    const entries = selection.map(entry).sort((a,b)=>a.id.localeCompare(b.id));
    const context = JSON.stringify([target,entries]);
    const recent = turns.slice(-6).reverse();
    const boundary = recent.findIndex(t=>t.context !== context);
    const previous = (boundary<0 ? recent : recent.slice(0,boundary)).reverse();
    const batches: Preview["batches"] = [];
    for (let i=0; i<entries.length; i+=batchSize) {
      const history = previous.flatMap(t=>{
        const answer = t.answers[i/batchSize];
        if (!answer) return [];
        const summary = t.summaries[i/batchSize];
        return [{question:t.question, answer:summary ? `${answer}\n当时建议（非执行结果）：\n${summary}` : answer}];
      });
      batches.push({entries:entries.slice(i,i+batchSize),history});
    }
    setError(""); setBatch(0);
    setPreview({target,context,batches,question:draft.trim()});
  }
  async function run() {
    if (!preview || busy) return;
    stop.current=false; setRunning(true); setStopping(false); setError("");setBatch(0);
    const {question,context,target,batches} = preview;
    const next:Turn = {question,context,answers:[],proposals:[],summaries:[],count:0};
    try {
      for (let i=0; i<batches.length && !stop.current; i++) {
        setBatch(i);
        const result = await api<Result>("library-ai/chat",{...target, ...batches[i], instruction:question, confirmed:true});
        next.answers.push(result.answer);
        // Echo only the proposed labels and batch-local numbers, not local
        // IDs, the user's original tags/folders, or the apply credentials.
        next.summaries.push(result.suggestions.map(s=>{
          const number = batches[i].entries.findIndex(p=>p.id===s.id)+1;
          return `${number}. ${[s.collection,...s.tags.map(t=>"#"+t)].filter(Boolean).join(" · ")}`;
        }).join("\n"));
        next.count+=batches[i].entries.length;
        next.proposals.push(...result.suggestions.map(s=>({...s,ticket:result.ticket,add:false,move:false})));
      }
    } catch(e) {setError(fail(e));}
    finally {
      if (mounted.current && next.answers.length) {
        setTurns([...turns.slice(-29).map(t=>({...t,proposals:[]})),next]); setDraft("");
        if (next.answers.length<batches.length) setError(old=>old+` 只完成了 ${next.answers.length} / ${batches.length} 批。`);
      }
      setRunning(false); setPreview(undefined);
    }
  }
  function revise(fn:(r:Review)=>Review) {
    if (last && !busy) setTurns([...turns.slice(0,-1), {...last,proposals:last.proposals.map(fn)}]);
  }
  async function commit(turn:Turn, undo=false) {
    if (busy || (undo ? !turn.receipt?.batch : !selected.length || turn!==last)) return;
    setSaving(true);setError("");
    try {
      const choices=selected.map(({id,ticket,add,move})=>({id,ticket,tags:add,collection:move}));
      const receipt = undo ? {batch:"", ...await api<{count:number}>("library-ai/undo/"+turn.receipt!.batch,{})} :
        await api<Receipt>("library-ai/apply", {choices,confirmed:true});
      if (mounted.current) setTurns(turns.map(t=>t===turn ? {...t,receipt} : t));
      await refresh();
    } catch(e) {setError(fail(e));} finally {setSaving(false);}
  }
  return <Modal title="文献库对话" wide close={cancel}>
    <div className="libraryAI">
      <div className="aiScope row space wrap">
        <select aria-label="整理范围" value={scope} disabled={busy || !!preview} onChange={e=>setScope(e.target.value as Scope)}>
          <option value="all">整个文献库 · {library.length} 项</option>
          {range.rows && <option value="rows">当前筛选 · {rows.length} 项</option>}
          {!!range.picked?.length && <option value="picked">已勾选 · {picked.length} 项</option>}
        </select>
        <label><input type="checkbox" checked={missing} disabled={busy || !!preview} onChange={e=>setMissing(e.target.checked)}/>仅缺分类或标签</label>
        <button disabled={busy || !!preview} onClick={()=>{setTurns([]);setDraft("");setError("");input.current?.focus();}}><Plus/>新对话</button>
      </div>
      {preview && current ? <>
        <div className="aiLog scroll" key={batch}>
          <b>{preview.target.model} · {preview.batches.length} 次请求</b>
          <small>{preview.target.base}</small>
          <p className="note">只发送本批编号、题名、出版物、年份、类型和下方对话（含之前的建议）。不附带正文、笔记或库内分类标签。服务商可能收费。</p>
          {!!turns.length && !current.history.length && <p className="note">本批没有匹配的对话记录，不发送历史消息。</p>}
          {!!current.history.length && <details><summary>最近 {current.history.length} 轮对话（本批）</summary>
            {current.history.map((h,i)=><div key={i}><p className="aiQuestion">{h.question}</p><p>{h.answer}</p></div>)}
          </details>}
          <p className="aiQuestion">{preview.question}</p>
          <div className="aiList">{current.entries.map((p,i)=><div className="aiSource" key={p.id}>
            <small>{i+1}</small><div><b>{p.title}</b><small>{[p.journal,p.year,p.itemType].filter(Boolean).join(" · ")}</small></div>
          </div>)}</div>
        </div>
        {running ? <div className="row space wrap foot">
          <span role="status">正在请求第 {batch+1} / {preview.batches.length} 批</span>
          <button className="border" disabled={stopping} onClick={cancel}>{stopping?"等待本批结束…":"停止后续批次"}</button>
        </div> : <div className="row wrap foot">
          {preview.batches.length>1 && <><button disabled={!batch} onClick={()=>setBatch(batch-1)}>上一批</button>
            <small>{batch+1}/{preview.batches.length}</small><button disabled={batch===preview.batches.length-1} onClick={()=>setBatch(batch+1)}>下一批</button></>}
          <div className="grow"/><button onClick={cancel}>取消发送</button><button className="primary" onClick={run}>确认发送</button>
        </div>}
      </> : <>
        <div className="aiLog scroll" ref={log} role="log" aria-label="对话记录">
          {!turns.length && <div className="aiWelcome">
            <h3>想从哪篇读起？</h3>
            <p>根据题录找文献、讨论阅读顺序，或直接告诉我怎么分类。修改前由你勾选确认。</p>
            {examples.map(q=><button key={q} className="border" onClick={()=>{setDraft(q);input.current?.focus();}}>{q}</button>)}
          </div>}
          {turns.map((t,i)=><section key={i} className="aiTurn">
            <p className="aiQuestion">{t.question}</p>
            <small>基于 {t.count} 条题录</small>
            {t.answers.map((a,j)=><div key={j}>
              {t.answers.length>1 && <small>第 {j+1} 批</small>}<p>{a}</p>
            </div>)}
            {t.receipt ? <div className="row wrap"><span>{t.receipt.batch?"已整理":"已撤销"} {t.receipt.count} 项</span>
              {t.receipt.batch && <button className="link" disabled={saving} onClick={()=>commit(t,true)}><RotateCcw/>撤销本次整理</button>}
            </div> : t===last && !!t.proposals.length && <>
              <div className="row wrap aiPresets">
                <b>{t.proposals.length} 项建议 · 尚未写入</b>
                <button className="border" onClick={()=>revise(r=>({...r,add:!!r.tags.length}))}>全选新标签</button>
                <button className="border" onClick={()=>revise(r=>({...r,move:!!r.collection && !r.before.collection}))}>仅填空分类</button>
                <button onClick={()=>revise(r=>({...r,add:false,move:false}))}>清空勾选</button>
              </div>
              <div className="aiList" role="region" aria-label="整理建议">
                {t.proposals.map(r=><section key={r.id}>
                  <b>{r.title}</b><small>{r.reason}</small>
                  {!!r.tags.length && <label><input type="checkbox" disabled={saving} aria-label={"采用标签 "+r.title} checked={r.add}
                    onChange={()=>revise(x=>x.id===r.id?{...x,add:!x.add}:x)}/><span>追加标签</span><strong>{r.tags.map(t=>"#"+t).join("  ")}</strong></label>}
                  {!!r.collection && <label><input type="checkbox" disabled={saving} aria-label={"采用分类 "+r.title} checked={r.move}
                    onChange={()=>revise(x=>x.id===r.id?{...x,move:!x.move}:x)}/><span>调整分类</span><span>{r.before.collection || "未分类"} → <strong>{r.collection}</strong></span></label>}
                </section>)}
              </div>
              <div className="row end"><button className="primary aiApply" disabled={saving || !selected.length} onClick={()=>commit(t)}><Check/>更新 {selected.length} 个条目</button></div>
            </>}
          </section>)}
        </div>
        {error && <p className="error" role="alert">{error}</p>}
        {!cfg.configured && <div className="row wrap"><span>{modelHint(cfg)}</span>{!cfg.shared && <button className="link" onClick={()=>{close();pop({kind:"settings"});}}>配置 API</button>}</div>}
        <div className="aiComposer">
          <textarea autoFocus rows={2} aria-label="消息" maxLength={2000} placeholder="询问文献或继续调整建议…" value={draft} disabled={saving}
            onChange={e=>setDraft(e.target.value)} onKeyDown={e=>{
              if (e.key==="Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {e.preventDefault();prepare();}
            }}/>
          <div className="row space wrap"><small>{selection.length>8192?"最多 8192 项，请缩小范围": selection.length ? `${selection.length} 篇 · 不含电子书` : "当前范围没有文献"}</small>
            <button className="primary" onClick={prepare} disabled={!allowed}>预览发送内容<ArrowUp/></button></div>
        </div>
      </>}
    </div>
  </Modal>;
}
