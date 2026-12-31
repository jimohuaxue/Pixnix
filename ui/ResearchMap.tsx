import { useEffect, useState } from "react";
import { api, Busy, fail, type Paper } from "./core";
import type { Card } from "./Evidence";

type Edge = { from: string; to: string; block: string; text: string };
type Difference = { metric: string; method: string; unit: string; condition: string; cards: string[] };
type Report = { edges: Edge[]; differences: Difference[] };

function Network({ edges, papers }: { edges: Edge[]; papers: Paper[] }) {
  const [focus, choose] = useState(edges[0]?.from || "");
  const [query, search] = useState("");
  const titles = new Map(papers.map(p => [p.id, p.title]));
  const incoming = edges.filter(e => e.to === focus), outgoing = edges.filter(e => e.from === focus);
  function branch(list: Edge[], direction: "from" | "to") {
    return <div className="researchBranch">
      <b>{direction === "from" ? "引用它的论文" : "它引用的论文"} · {list.length}</b>
      {list.map(e => <div className="studyEdge" key={e[direction]}>
        <button className="link" onClick={() => choose(e[direction])}>{titles.get(e[direction])}</button>
        <details><summary>引用条目 · {e.block}</summary>{e.text}</details>
      </div>)}
    </div>;
  }
  return <>
    <div className="row wrap"><b>{papers.length} 篇文献 · {edges.length} 条库内引用</b>
      <input className="grow" aria-label="筛选图谱节点" placeholder="按题名找中心文献" value={query} onChange={e => search(e.target.value)}/>
      <select aria-label="中心文献" value={focus} onChange={e => choose(e.target.value)}>
        {papers.filter(p => p.id === focus || p.title.toLowerCase().includes(query.trim().toLowerCase())).map(p =>
          <option key={p.id} value={p.id}>{p.title}</option>)}
      </select>
    </div>
    <p className="note">箭头从引用方指向被引方。点击相邻题名可切换中心。仅显示当前范围内按 DOI 或唯一题名匹配的参考条目，不是全网被引次数。</p>
    {edges.length ? <div className="researchNetwork">
      {branch(incoming, "from")}<span aria-hidden>→</span>
      <div className="studyNode"><small>中心文献</small><strong>{titles.get(focus)}</strong>
        {!incoming.length && !outgoing.length && <p>在此范围内无连线</p>}</div>
      <span aria-hidden>→</span>{branch(outgoing, "to")}
    </div> : <p>当前文献之间未匹配到引用。可扩大到整个项目或全库。</p>}
  </>;
}

export default function ResearchMap({ papers, cards, differences }: {
  papers: Paper[]; cards: Card[]; differences: boolean;
}) {
  const [data, setData] = useState<Report>(), [error, warn] = useState("");
  const key = JSON.stringify(papers.map(p => p.id));
  useEffect(() => {
    let active = true;
    const ids: string[] = JSON.parse(key);
    if (!ids.length || ids.length > 100) return;
    setData(undefined); warn("");
    api<Report>("research/inspect", {ids}).then(r => { if (active) setData(r); })
      .catch(e => { if (active) warn(fail(e)); });
    return () => { active = false; };
  }, [key]);
  if (!papers.length || papers.length > 100) return <p>请选择 1 至 100 篇文献或切换到较小的项目。</p>;
  if (error) return <p role="alert" className="error">{error}</p>;
  if (!data) return <Busy text="核对库内引用与已录入的证据…"/>;
  if (!differences) return <Network edges={data.edges} papers={papers}/>;
  const lookup = new Map(cards.map(c => [c.id,c]));
  return <>
    <p className="note">只核对不同论文中指标名、单位、研究方式和非空条件都一致的原文数值卡。差异不等于矛盾，还应检查器件、误差和样本。</p>
    {!data.differences.length && <p>暂未发现满足以上条件的差异。没有足够可比证据时也会留空。</p>}
    {data.differences.map(g => <section className="studyDiff" key={JSON.stringify(g.cards)}>
      <h3>{g.metric} · {g.method} · {g.condition}</h3>
      {g.cards.map(id => {
        const card = lookup.get(id);
        if (!card) return <p key={id}>证据已更新，请重新打开工作台。</p>;
        return <a className="row" key={id} href={`#/evidence/${id}`} target="_blank" rel="noreferrer">
          <b>{card.value}</b><span>{papers.find(p => p.id === card.pid)?.title}</span>
        </a>;
      })}
    </section>)}
  </>;
}
