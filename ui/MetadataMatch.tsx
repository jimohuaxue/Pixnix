import { useEffect, useRef, useState } from "react";
import { ChevronDown, Sparkles } from "lucide-react";
import { api, fail, modelHint, modelTarget, publicationTypes, useDesk, type Paper } from "./core";
import { doi as normalizeDoi } from "./Intake";
import "./metadata-match.css";

const labels = { title:"标题", doi:"DOI", authors:"作者", itemType:"文献类型", journal:"出版物 / 期刊",
  year:"年份", published:"发表日期", volume:"卷次", issue:"期刊号", pages:"页码", publisher:"出版机构" };
type Field = keyof typeof labels;
type Source = "catalog" | "doi" | "title";
type Candidate = {fields: Partial<Pick<Paper,Field>>; reason:string; warning?:string};
type Preview = {candidates:Candidate[]; blocked:number; input:unknown; ticket:string};
const fields = Object.keys(labels) as Field[];
const show = (field:Field, value?:string) => field === "itemType" ? publicationTypes[(value || "journal") as Paper["itemType"]] : value || "未填写";

export default function MetadataMatch({paper, disabled, apply}: {
  paper:Partial<Paper>; disabled:boolean; apply:(patch:Candidate["fields"])=>void;
}) {
  const [opened,open]=useState(false);
  const [notice,inform]=useState("");
  const key=JSON.stringify(fields.map(k=>paper[k]));
  return <div className="full metaMatch">
    <button type="button" aria-expanded={opened} className="link" disabled={disabled} onClick={()=>{open(!opened);inform("");}}>
      <Sparkles/> AI 辅助匹配 <ChevronDown/>
    </button>
    {notice && <small role="status">{notice}</small>}
    {opened && <MatchReview key={key} paper={paper} disabled={disabled} apply={patch=>{
      apply(patch); open(false); inform(`已填入 ${Object.keys(patch).length} 项，保存文献后生效。`);
    }}/>}
  </div>;
}

function MatchReview({paper,disabled,apply}: {
  paper:Partial<Paper>; disabled:boolean; apply:(patch:Candidate["fields"])=>void;
}) {
  const {cfg,papers}=useDesk();
  const [source,chooseSource]=useState<Source>("catalog");
  const [confirm,ask]=useState<"query"|"model">();
  const [preview,setPreview]=useState<Preview>();
  const [choice,recommend]=useState<number>(), [index,select]=useState(0);
  const [caution,explain]=useState("");
  const [checked,check]=useState<Field[]>([]);
  const [busy,wait]=useState(""), [error,warn]=useState("");
  const serial=useRef(0);
  useEffect(()=>()=>{serial.current++;},[]);
  const locked=disabled || !!busy;
  const selected=preview?.candidates[index];
  const duplicate=selected?.fields.doi && papers.find(p=>p.id!==paper.id && normalizeDoi(p.doi)===selected.fields.doi);
  const diffs=fields.filter(k=>selected?.fields[k] && selected.fields[k]!== (paper[k] || (k==="itemType"?"journal":"")));
  const journal=paper.journal?.trim(), title=paper.title?.trim(), doi=paper.doi?.trim();
  function switchCandidate(i:number) { select(i); check([]); warn(""); }
  function start(s:Source) {
    chooseSource(s); setPreview(undefined); recommend(undefined); switchCandidate(0);
    if (s==="catalog") void find(s); else ask("query");
  }
  async function find(s:Source) {
    const run=++serial.current;
    ask(undefined); wait("正在查找候选…"); warn("");
    try {
      const current=s==="catalog" ? {journal,itemType:paper.itemType} :
        {title,doi,journal,year:paper.year,authors:paper.authors,itemType:paper.itemType};
      const result=await api<Preview>("metadata-match/preview",{source:s,current,confirmed:s!=="catalog"});
      if (run===serial.current) setPreview(result);
    } catch(e) { if (run===serial.current) warn(fail(e)); }
    finally { if (run===serial.current) wait(""); }
  }
  async function pick() {
    if (!preview?.ticket || locked || !cfg.configured) return;
    if (confirm!=="model") {ask("model");return;}
    const run=++serial.current;
    ask(undefined); wait("正在核对候选…"); warn(""); recommend(undefined);
    try {
      const result=await api<{choice:number; warning?:string}>("metadata-match/pick",{
        ticket:preview.ticket,...modelTarget(cfg),confirmed:true});
      if (run!==serial.current) return;
      recommend(result.choice);
      explain(result.warning || "");
      if (result.choice && !checked.length) switchCandidate(result.choice-1);
    } catch(e) { if (run===serial.current) warn(fail(e)); }
    finally {if (run===serial.current) wait("");}
  }
  function fill() {
    if (!selected || !checked.length || locked || duplicate) return;
    const patch=Object.fromEntries(checked.map(k=>[k,selected.fields[k]]));
    const year=patch.year || paper.year, published=patch.published || paper.published;
    if ((patch.year || patch.published) && year && published && year!==published.slice(0,4))
      return warn("年份与发表日期不一致，请一起核对这两项。");
    if (patch.published && !year) return warn("保存日期会补入年份，请同时勾选年份。");
    if ((patch.journal || patch.itemType) && (paper.impactFactor || paper.impactYear || paper.impactSource))
      return warn("有手填 IF，请先核对并清空旧 IF、统计年和来源，再更改期刊或类型。");
    apply(patch);
  }
  return <div className="matchArea">
    <p>本机只匹配刊名。核对整篇题录，优先用 DOI，没有 DOI 时可用题名。联网前会单独确认。</p>
    {!confirm && <div className="row wrap tight">
      <button type="button" className="border" disabled={locked || !journal || (!!paper.itemType && paper.itemType!=="journal")} onClick={()=>start("catalog")}>匹配本机刊名</button>
      <button type="button" className="border" disabled={locked || !doi} onClick={()=>start("doi")}>按 DOI 查询</button>
      <button type="button" className="border" disabled={locked || !title} onClick={()=>start("title")}>按题名查询</button>
    </div>}
    {confirm==="query" && <div className="matchConfirm">
      <b>仅向 Crossref 发送以下{source==="doi"?" DOI":"题名"}，不调用 AI：</b>
      <p>{source==="doi"?doi:title}</p>
      <button type="button" onClick={()=>ask(undefined)}>取消查询</button>
      <button type="button" className="primary" disabled={locked} onClick={()=>find(source)}>确认查询 Crossref</button>
    </div>}
    {busy && <div role="status">{busy}<button type="button" onClick={()=>{serial.current++;wait("");warn("已停止等待，已发出的请求可能仍会完成。");}}>停止等待</button></div>}
    {error && <p role="alert" className="error">{error}</p>}
    {preview && !preview.candidates.length && <p>未找到合适的候选。请核对题名、DOI 或刊名，不会自动补写。</p>}
    {!!preview?.blocked && <p>排除 {preview.blocked} 条冲突或信息不足的记录。</p>}
    {preview && selected && <>
      {confirm==="model" ? <div className="matchConfirm">
        <b>确认发送到 {cfg.base} · {cfg.model}</b>
        <p>只发送下列题录信息及匹配指令。不含摘要、标签、笔记、封面和 PDF。可能产生费用。{cfg.base.startsWith("http:") && " 当前连接为明文 HTTP。"}</p>
        <pre className="scroll">{JSON.stringify(preview.input,null,2)}</pre>
        <button type="button" onClick={()=>ask(undefined)}>取消发送</button>
        <button type="button" className="primary" disabled={locked} onClick={pick}>确认发送</button>
      </div> : <>
        {preview.candidates.some(c=>!c.warning) ? <div className="row wrap tight matchRank">
          <button type="button" className="border" onClick={pick} disabled={locked || !cfg.configured}>AI 核对候选</button>
          <small>{cfg.configured ? `先预览发送内容 · ${cfg.active}` : modelHint(cfg)+"仍可手动核对。"}</small>
        </div> : <p>候选均有冲突，仅供人工核对，不调用模型。</p>}
        {choice!==undefined && <p role="status"><b>{choice ? `AI 建议候选 ${choice}，请核对版本和字段。` : caution || "AI 无法确定，请人工核对。"}</b></p>}
        {preview.candidates.length>1 && <div className="row wrap tight">
          {preview.candidates.map((c,i)=><button key={i} type="button" className={index===i?"active":""} aria-pressed={index===i}
            title={c.fields.title || c.fields.journal} disabled={locked} onClick={()=>switchCandidate(i)}>候选 {i+1}{choice===i+1?" · AI":""}</button>)}
        </div>}
        <p>{source==="catalog"?"本机期刊目录":"Crossref"} · {selected.reason}</p>
        {selected.warning && (choice!==0 || selected.warning!==caution) && <p className="error">{selected.warning}本条仅供人工核对。</p>}
        {selected.fields.title && <b>{selected.fields.title}</b>}
        {selected.fields.doi && <p><a href={`https://doi.org/${selected.fields.doi.split("/").map(encodeURIComponent).join("/")}`} target="_blank" rel="noreferrer">{selected.fields.doi} ↗</a></p>}
        {duplicate && <p role="alert" className="error">此 DOI 已属于《{duplicate.title}》，不能套用到另一篇。</p>}
        {!diffs.length ? <p>候选中可核对的字段均与当前表单一致。</p> : <>
          <div className="matchDiff"><div><b>采用字段</b><b>当前表单</b><b>候选值</b></div>
            {diffs.map(k=><label key={k}><span><input type="checkbox" checked={checked.includes(k)} aria-label={`采用${labels[k]}`}
              disabled={locked || !!duplicate} onChange={e=>{warn("");check(e.target.checked?[...checked,k]:checked.filter(v=>v!==k));}}/>{labels[k]}</span>
              <span>{show(k,paper[k])}</span><strong>{show(k,selected.fields[k])}</strong></label>)}
          </div>
          <div className="row tight wrap"><button type="button" className="primary" disabled={locked || !!duplicate || !checked.length} onClick={fill}>填入勾选字段</button>
            <small>只改表单，保存后生效</small></div>
        </>}
      </>}
    </>}
  </div>;
}
