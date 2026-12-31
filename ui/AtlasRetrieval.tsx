import { useEffect, useRef, useState } from "react";
import { api, fail, type Paper } from "./core";
import { main, words, type Link } from "./paperGraph";
import type { Excerpt } from "./ResearchNotes";

type Hit = Pick<Excerpt, "doc" | "page" | "block" | "quote"> & {source:string};
type Result = {pid:string; hits:Hit[]; limited:boolean; status:string};
export type Transfer = (prompt:string, excerpts:Excerpt[]) => void;

// A reflowed [2–4] may actually be [2, 3, 4] on the original PDF page.
// Expand the search terms only; never rewrite the returned source quote.
function variants(marker:string) {
  const parts=marker.slice(1,-1).split(/[,，;]/);
  const numbers=parts.flatMap(group=>{
    const [a,b=a]=group.split(/[–—-]/).map(Number);
    return Array.from({length:b-a+1},(_,i)=>a+i);
  });
  const result=new Set([marker,`[${numbers.join(", ")}]`,`[${numbers.join(",")}]`]);
  if (numbers.length>1 && numbers.every((n,i)=>n===numbers[0]+i)) {
    for (const dash of ["–","-","—"]) result.add(`[${numbers[0]}${dash}${numbers.at(-1)}]`);
  }
  return [...result];
}

// The graph determines both which works to search and which citation groups
// to try. Take a first pass across papers before allowing a second excerpt.
export default function AtlasRetrieval({get,ids,edges,mode,transfer}: {
  get:(id:string)=>Paper; ids:string[]; edges:Link[]; mode:string; transfer:Transfer;
}) {
  const [question,ask]=useState("");
  const [found,display]=useState<Excerpt[]>(), [checked,check]=useState(new Set<string>());
  const [busy,wait]=useState(false), [error,report]=useState(""), [limited,limit]=useState(false);
  const session=useRef(0);
  useEffect(()=>()=>{session.current++;},[]);
  const contexts=edges.flatMap(e=>[...e.contexts,...e.refs.flatMap(r=>r.mention ? [r.mention] : [])]);
  const scope=[...new Set([...ids,...contexts.map(c=>c.pid)])];
  const withText=scope.filter(id=>main(get(id)));
  const topic=[...new Set(edges.flatMap(e=>e.terms))];
  const prompt=mode==="连线" ? "这些原文怎样描述相关工作的联系与区别？区分引用方的描述和作者自己的结论。" :
    mode==="路径" ? "沿这条路径，哪些研究问题或方法相通？不要把相似性视为继承关系。" : "这些工作各自解决了什么问题，采用的方法有何关联？";
  function clear() {
    session.current++; display(undefined); report(""); limit(false); check(new Set()); wait(false);
  }
  async function retrieve() {
    clear(); wait(true);
    const run=session.current;
    const query=[...new Set(words(question))].slice(0,5);
    const anchors=[...new Set(contexts.flatMap(c=>variants(c.marker)))];
    const titles=[...new Set(ids.flatMap(id=>words(get(id).title).slice(0,3)))].slice(0,8);
    const terms=[...new Set([...query,...anchors.slice(0,6),...topic.slice(0,4),...titles,...anchors])]
      .filter(t=>t.length<=80).slice(0,13);
    if (!terms.length) { report("请输入检索关键词。"); wait(false); return; }
    const results:Result[]=[];
    try {
      for (let i=0; i<withText.length; i+=5) {
        const data=await api<Result[]>("evidence/scan",{ids:withText.slice(i,i+5),metric:terms[0],aliases:terms.slice(1),limit:16});
        if (session.current!==run) return;
        results.push(...data);
      }
      const ranked=results.flatMap(r=>r.hits.map(h=>{
        const s=h.quote.toLowerCase();
        const quoted=contexts.some(c=>c.doc===h.doc && variants(c.marker).some(marker=>s.includes(marker)));
        const hits=(keys:string[])=>keys.filter(t=>s.includes(t)).length;
        const title=words(get(r.pid).title).join(" ");
        const header=s.includes("@") || (title.length>=18 && words(s).join(" ").includes(title));
        const score=(quoted?30:0)+hits(query)*5+hits(topic.slice(0,8))*2+hits(titles)+(r.pid===ids[0]?1:0);
        return {score,h,pid:r.pid,header:header && !quoted};
      }).sort((a,b)=>Number(a.header)-Number(b.header) || b.score-a.score).slice(0,2).map((v,round)=>({...v,round})))
        .sort((a,b)=>a.round-b.round || b.score-a.score);
      const rows:Excerpt[]=[];
      for (const {pid,h} of ranked) {
        if (main(get(pid))?.id!==h.doc) throw Error("正文版本已变化，请重新打开地图。");
        if (!rows.some(s=>s.doc===h.doc && s.quote===h.quote)) rows.push({...h,pid,link:`#/evidence-source/${h.source}`});
      }
      limit(rows.length>8 || results.some(r=>r.limited || !["found","none"].includes(r.status)));
      display(rows.slice(0,8));
    } catch(e) { if (session.current===run) report(fail(e)); }
    finally { if (session.current===run) wait(false); }
  }
  return <section className="atlasRag">
    <h4>沿图提问</h4>
    <small>{mode} · {scope.length} 篇，{withText.length} 篇有正文{scope.length>ids.length && "（含共同引用方）"}</small>
    {!withText.length ? <p>当前范围没有可用正文。题录可供浏览，不作为回答来源。</p> : <>
      <textarea aria-label="沿图提问" maxLength={1200} rows={2} placeholder={prompt} value={question}
        onChange={e=>{ask(e.target.value);clear();}}/>
    </>}
    <div className="row wrap tight">
      <button className="border" disabled={!withText.length || busy} onClick={retrieve}>{busy ? "本机检索中…":"检索关系原文"}</button>
      {busy && <button onClick={clear}>停止</button>}
    </div>
    {error && <p role="alert" className="error">{error}</p>}
    {found && <>
      <p>{found.length ? `勾选要使用的原文 · ${found.length} 段` : "未匹配到原文，试试原文关键词。"}
        {limited && " 部分结果已截断或无法读取。"}</p>
      {found.map(s=><article key={s.link} className="atlasPassage">
        <label><input type="checkbox" checked={checked.has(s.link)} onChange={e=>{
          const next=new Set(checked); if (e.target.checked) next.add(s.link); else next.delete(s.link); check(next);
        }}/>{get(s.pid).title}</label>
        <blockquote>{s.quote}</blockquote>
        <a href={s.link} target="_blank" rel="noreferrer">核对原文 · {s.page?`第 ${s.page} 页`:s.block} ↗</a>
      </article>)}
      {!!found.length && <div className="atlasSend"><button className="primary" disabled={!checked.size}
        onClick={()=>transfer(question.trim() || prompt,found.filter(s=>checked.has(s.link)))}>带入联合问答</button>
        <small>尚未发送</small></div>}
    </>}
  </section>;
}
