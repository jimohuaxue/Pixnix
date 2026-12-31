import { useEffect, useState, type ReactNode } from "react";
import { api, pretty, type JournalInfo, type Paper } from "./core";
import "./journal.css";

export function metric(p: Paper) {
  if (p.impactFactor) return {factor:p.impactFactor, year:p.impactYear, source:p.impactSource || ""};
  return p.journalInfo || {factor:"", year:"", source:""};
}

// Original, deterministic journal monograms. No remote images or publisher artwork.
function monogram(name: string) {
  const words = name.toUpperCase().match(/[A-Z0-9]+/g) || [];
  const label = words.filter(w => !["THE", "IN", "OF", "AND"].includes(w)).map(w => w[0]).join("").slice(0, 5);
  const seed = Array.from(name).reduce((s, c) => (s * 31 + c.charCodeAt(0)) >>> 0, 0);
  const tone = ["#16598c", "#983b32", "#28605d", "#493b85", "#203657", "#9a4c16"][seed % 6];
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 160" width="120" height="160">
    <rect width="120" height="160" fill="${tone}"/>
    <path stroke="#e0ebfa" stroke-width="2" d="M12 14h96 M12 75h96"/>
    <text x="11" y="61" fill="white" font-family="sans-serif" font-weight="700" font-size="${label.length > 3 ? 23 : 39}">${label}</text>
    <g transform="translate(73 132) rotate(${seed % 120})" fill="none" stroke="#c3f4f6" stroke-width="1.8">
      ${Array.from({length: 11}, (_, i) => `<ellipse rx="75" ry="${13+i}" transform="rotate(${i*7})"/>`).join("")}
    </g></svg>`;
  return `data:image/svg+xml,${encodeURIComponent(svg)}`;
}

function thumbnail(p: Partial<Paper>) {
  if (p.coverId && p.id) return `/api/papers/${p.id}/cover/${p.coverId}`;
  return p.journalInfo ? monogram(p.journalInfo.name) : "";
}
function description(p: Partial<Paper>) {
  if (!p.coverId) return "期刊识别图";
  return p.coverKind === "issue" ? `当期封面 · 卷 ${p.volume} 期 ${p.issue}` : "自定义期刊封面";
}

export function Impact({paper}: {paper: Paper}) {
  const m = metric(paper);
  return m.factor ? <span className="journalIF" title="期刊影响因子 · 年份为指标统计年，不是论文发表年">
    IF {m.factor} <span>{m.year || "年份未填"}</span>
  </span> : null;
}
export function CoverThumb({paper}: {paper: Paper}) {
  const src = thumbnail(paper);
  return src ? <img className="journalThumb" loading="lazy" alt={description(paper)} title={description(paper)} src={src}/> : null;
}
export function JournalCard({paper, fallback=null}: {paper: Paper; fallback?:ReactNode}) {
  const src = thumbnail(paper);
  if (!src && !metric(paper).factor) return fallback;
  return <div className="journalCard">
    {src && (paper.coverId ? <a href={src} target="_blank" rel="noreferrer" title="放大查看封面"><CoverThumb paper={paper}/></a> : <CoverThumb paper={paper}/>)}
    <div>
      <b>{pretty(paper) || "期刊信息"}</b>
      <Impact paper={paper}/>
      {src && <span>{description(paper)}</span>}
    </div>
  </div>;
}

export type CoverChoice = {kind:"issue"|"journal"; file:File} | {kind:"remove"};
export async function coverPayload(choice:CoverChoice|undefined, expected:string) {
  if (!choice) return;
  if (choice.kind === "remove") return {kind:choice.kind,expected};
  const image = await new Promise<string>((resolve,reject)=>{
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1]);
    reader.onerror = () => reject(Error("无法读取封面图片"));
    reader.readAsDataURL(choice.file);
  });
  return {kind:choice.kind,expected,image};
}
const normalize = (name:string) => name.normalize("NFKC").trim().toLowerCase().replace(/\s+/g," ");

export function CoverField({paper,choice,change,disabled}: {
  paper:Partial<Paper>; choice?:CoverChoice; change:(next?:CoverChoice)=>void; disabled:boolean;
}) {
  const [entries, setEntries] = useState<JournalInfo[]>([]);
  const [preview,show] = useState(""), [error,warn] = useState("");
  const file = choice && choice.kind !== "remove" ? choice.file : undefined;
  useEffect(()=>{
    let active=true;
    api<JournalInfo[]>("journal-catalog").then(items=>{if (active) setEntries(items);})
      .catch(()=>{if (active) warn("期刊目录暂不可用，仍可手动录入。");});
    return ()=>{active=false;};
  },[]);
  useEffect(()=>{
    if (!file) { show(""); return; }
    const url=URL.createObjectURL(file);
    show(url);
    return ()=>URL.revokeObjectURL(url);
  },[file]);
  const isJournal=!paper.itemType || paper.itemType==="journal";
  const match=isJournal ? entries.find(j=>normalize(j.name)===normalize(paper.journal || "")) : undefined;
  const current={...paper,journalInfo:match,coverId:choice ? "" : paper.coverId};
  const src=file ? preview : thumbnail(current);
  function upload(f?:File) {
    if (!f) return;
    warn("");
    if (f.size>5*1024*1024 || !["image/png","image/jpeg","image/webp"].includes(f.type)) {
      warn("请选择 5 MB 以内的 JPG、PNG 或 WebP 图片。"); return;
    }
    change({file:f,kind:paper.coverKind || "journal"});
  }
  return <div className="full journalEdit">
    <datalist id="journalNames">{entries.map(j=><option key={j.name} value={j.name}/>)}</datalist>
    {src && <div className="journalPreview"><img src={src} alt="封面预览"/></div>}
    <div className="journalChoices">
      <div className="journalMatch">
        {match?.factor ? <>期刊目录 · IF {match.factor}（{match.year}）</> : "期刊信息"}
        {src && !file && <small> · {description(current)}</small>}
      </div>
      <small>手填 IF 优先；全部留空时按刊名匹配。识别图由本机生成，不是出版商封面。</small>
      {isJournal && <label className="field">选择封面图片
        <input type="file" accept="image/jpeg,image/png,image/webp" disabled={disabled}
          onChange={e=>{upload(e.currentTarget.files?.[0]); e.currentTarget.value="";}}/>
      </label>}
      {choice && choice.kind!=="remove" && <label className="field">封面类型
        <select disabled={disabled} value={choice.kind} onChange={e=>change({file:choice.file,kind:e.target.value==="issue"?"issue":"journal"})}>
          <option value="journal">期刊通用图 · 仅用于本篇</option><option value="issue">当期封面 · 需要卷次和期刊号</option>
        </select>
      </label>}
      <div className="row wrap tight">
        {paper.coverId && choice?.kind!=="remove" && <button type="button" className="link" disabled={disabled}
          onClick={()=>{change({kind:"remove"});warn("");}}>移除自定义封面</button>}
        {choice && <button type="button" disabled={disabled} onClick={()=>{change();warn("");}}>撤销封面更改</button>}
      </div>
      {choice?.kind==="remove" && <small>保存后移除自定义图片，已匹配期刊恢复识别图。</small>}
      {error && <span role="alert" className="error">{error}</span>}
    </div>
  </div>;
}
