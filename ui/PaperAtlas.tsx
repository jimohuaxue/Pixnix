import { useEffect, useState } from "react";
import { ArrowLeft, ArrowUpRight, Search } from "lucide-react";
import { Busy, fail, type Paper } from "./core";
import { buildGraph, kinds, links, main, other, shortest, touches, type Edge, type Kind, type Link } from "./paperGraph";
import AtlasCanvas from "./AtlasCanvas";
import { JournalCard } from "./Journal";
import AtlasRetrieval, { type Transfer } from "./AtlasRetrieval";
import "./atlas.css";

const types = Object.keys(kinds) as Kind[];

export default function PaperAtlas({papers,transfer}: {papers:Paper[]; transfer:Transfer}) {
  const [edges,load]=useState<Edge[]>(), [error,warn]=useState("");
  const [visible,show]=useState(new Set(types));
  const [focus,select]=useState(""), [selected,inspect]=useState("");
  const [query,search]=useState(""), [end,target]=useState(""), [local,narrow]=useState(false);
  const [trail,remember]=useState<string[]>([]);
  const key=JSON.stringify(papers.map(p=>[p.id,p.title,p.abstract,main(p)?.id]));
  useEffect(()=>{
    if (!papers.length || papers.length>100) return;
    let active=true;
    load(undefined); warn("");
    buildGraph(papers,()=>active).then(data=>{
      if (!active) return;
      const degree=(id:string)=>data.filter(e=>touches(e,id)).length;
      const first=[...papers].sort((a,b)=>degree(b.id)-degree(a.id))[0];
      load(data); select(first.id); inspect(""); target(""); remember([]);
    }).catch(e=>{if (active) warn(fail(e));});
    return ()=>{active=false;};
  },[key]);
  if (!papers.length || papers.length>100) return <p>请在文献库勾选 1 至 100 篇后点「联合研究」，或切换研究项目。</p>;
  if (error) return <p className="error" role="alert">{error}</p>;
  if (!edges) return <Busy text="正在本机匹配引用、共引段落和主题…"/>;
  const index=new Map(papers.map(p=>[p.id,p]));
  const get=(id:string)=>index.get(id)!;
  const paper=get(focus);
  if (!paper) return <p>范围已变化，正在更新。</p>;
  const graph=links(edges,visible);
  const adj=graph.filter(e=>touches(e,focus));
  const near=new Set([focus,...adj.map(e=>other(e,focus))]);
  const path=shortest(graph,focus,end);
  const chosen=graph.find(e=>e.key===selected);
  const scope=chosen ? [chosen.a,chosen.b] : end ? path : [...near];
  const connections=chosen ? [chosen] : end ? graph.filter(e=>path.includes(e.a) && path.includes(e.b)) : adj;
  const retrieval=scope.length ? <AtlasRetrieval key={JSON.stringify([scope,connections.map(e=>e.key),...visible])}
    get={get} ids={scope} edges={connections} mode={chosen ? "连线" : end ? "路径" : "当前论文及邻居"} transfer={transfer}/> : null;
  const list=local ? papers.filter(p=>near.has(p.id)) : papers;
  const shown=local ? graph.filter(e=>near.has(e.a) && near.has(e.b)) : graph;
  const term=query.toLocaleLowerCase().trim();
  const matches=term ? papers.filter(p=>[p.title,p.year,p.authors,p.doi,p.abstract].join(" ").toLocaleLowerCase().includes(term)) : [];
  function visit(id:string,back=false) {
    if (back) remember(trail.slice(0,-1));
    else if (id!==focus) remember([...trail.slice(-49),focus]);
    select(id); search(""); inspect(""); target("");
  }
  function open(e:Link) { inspect(e.key); target(""); search(""); }
  function title(id:string) {
    return <button className="atlasTitle" onClick={()=>visit(id)}>{get(id).title}</button>;
  }
  return <div className="atlas">
    <div className="atlasControls row wrap">
      <form className="atlasFind row tight" onSubmit={e=>{e.preventDefault(); if(matches.length) visit(matches[0].id);}}>
        <Search/><input type="search" aria-label="找论文" placeholder="题名、作者、年份、DOI" value={query} onChange={e=>search(e.target.value)}/>
        {term && <div className="atlasResults scroll">
          {matches.length ? matches.map(p=><button key={p.id} type="button" onClick={()=>visit(p.id)}>{p.year}　{p.title}</button>) : <span>未匹配到论文</span>}
        </div>}
      </form>
      <div className="row tight atlasKinds">
        {types.map(kind=><button key={kind} data-kind={kind} aria-pressed={visible.has(kind)} onClick={()=>{
          const next=new Set(visible); if (next.has(kind)) next.delete(kind); else next.add(kind);
          show(next); inspect("");
        }}><i/>{kinds[kind]}</button>)}
      </div>
      <div className="grow"/>
      <div className="seg">
        <button className={!local?"active":""} onClick={()=>narrow(false)}>全图</button>
        <button className={local?"active":""} onClick={()=>{narrow(true); target(""); inspect("");}}>只看邻居</button>
      </div>
    </div>
    <div className="atlasMain">
      <div className="atlasSpace">
        <AtlasCanvas papers={list} links={shown} focus={focus} selected={selected} path={path} onNode={id=>visit(id)} onEdge={open}/>
        <div className="atlasLegend row wrap"><b>{list.length} 篇 · {shown.length} 条连线</b><span>● 有正文　○ 仅题录</span><span>拖动节点或空白处 · 滚轮缩放 · 点线查看依据</span></div>
      </div>
      <aside className="atlasInspector scroll" key={focus+selected}>
        {chosen ? <>
          <button className="link" onClick={()=>inspect("")}><ArrowLeft/>返回论文</button>
          <div className="atlasPair">{title(chosen.a)}<small>{chosen.refs.length>1 ? "互相引用" : chosen.refs.length ? "↓ 引用" : "与"}</small>{title(chosen.b)}</div>
          {chosen.refs.map(r=><section key={r.from}><h4>直接引用 · {r.block}</h4>
            {r.mention && <><b>引用上下文 · {r.mention.marker}</b><blockquote>{r.mention.text}</blockquote></>}
            <details><summary>查看参考条目</summary><small>来自《{get(r.from).title}》</small><blockquote>{r.text}</blockquote></details>
            <a href={`#/read/${r.from}/${r.doc}`} target="_blank" rel="noreferrer">打开引用方附件 ↗</a></section>)}
          {chosen.contexts.map(c=><section key={c.doc+c.block+c.marker}>
            <h4>同处被引 · {c.marker}</h4>{title(c.pid)}
            <blockquote>{c.text}</blockquote><small>同一组引文编号 · {c.block}，不代表观点一致。</small>
          </section>)}
          {!!chosen.terms.length && <section><h4>主题相近</h4><strong>{chosen.terms.join(" · ")}</strong>
            <p>根据题名、已有摘要及正文高频词匹配。词语重合不代表引用、继承或改进。</p></section>}
          {retrieval}
        </> : <>
          <div className="row space"><small>{[paper.year, main(paper)?"有正文":"仅题录", `${adj.length} 篇相邻`].filter(Boolean).join(" · ")}</small>
            {!!trail.length && <button className="link" onClick={()=>visit(trail.at(-1)!,true)}><ArrowLeft/>上一步</button>}
          </div>
          <h3>{paper.title}</h3>
          <JournalCard paper={paper}/>
          <small>{paper.authors}</small>
          {paper.abstract && <details><summary>题录摘要</summary>{paper.abstract}</details>}
          <div className="row wrap atlasLinks">
            {main(paper) && <a href={`#/read/${paper.id}/${main(paper)!.id}`} target="_blank" rel="noreferrer">阅读原文 ↗</a>}
            {paper.doi && <a href={`https://doi.org/${encodeURI(paper.doi)}`} rel="noreferrer" target="_blank">DOI ↗</a>}
          </div>
          <select aria-label="路径终点" value={end} onChange={e=>{target(e.target.value);narrow(false);}}>
            <option value="">到另一篇的路径…</option>
            {papers.filter(p=>p.id!==focus).map(p=><option key={p.id} value={p.id}>{p.year} {p.title}</option>)}
          </select>
          {end && <section className="atlasPath">{path.length ? <>
            <b>{path.length-1} 步 · 忽略箭头方向</b>
            {path.map((id,i)=><div key={id}>{i>0 && <small>↳ {kinds[graph.find(e=>touches(e,id)&&touches(e,path[i-1]))!.kind]}</small>}{title(id)}</div>)}
          </> : "在当前关系中没有找到路径"}</section>}
          {retrieval}
          <section><h4>相关工作</h4>
            {!adj.length && <p>当前关系下没有相邻论文。试试打开其他连线，或扩大研究范围。</p>}
            {adj.map(e=>{
              const id=other(e,focus);
              return <div key={e.key} className="atlasNeighbor" data-kind={e.kind}>
                <button className="atlasWhy" onClick={()=>open(e)}><i/>{e.kind==="cite" ? (e.a===focus?"它引用了":"被这篇引用") : kinds[e.kind]} · 查看依据 <ArrowUpRight/></button>
                {title(id)}
              </div>;
            })}
          </section>
        </>}
      </aside>
    </div>
  </div>;
}
