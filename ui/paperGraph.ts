import { api, type Paper } from "./core";

export const kinds = { cite: "直接引用", together: "同处被引", topic: "主题相近" } as const;
export type Kind = keyof typeof kinds;
type Reference = { from: string; to: string; doc: string; block: string; text: string; mention?: Context };
export type Context = { pid: string; doc: string; block: string; text: string; marker: string };
export type Edge = {
  key: string; a: string; b: string; refs: Reference[]; contexts: Context[]; terms: string[]; score: number;
};
export type Link = Edge & { kind: Kind };
export const other = (e: Edge, id: string) => e.a === id ? e.b : e.a;
export const touches = (e: Edge, id: string) => e.a === id || e.b === id;
export const pair = (a: string, b: string) => [a, b].sort().join("_");
export const main = (p: Paper) => p.docs.find(d => d.part === "main");

const stop = new Set(("the and for with from via are its that this their our between through into based using used use over under than which can " +
  "was were not has have more how why what does work works approach proposed paper study research show shown demonstrate results " +
  "figure fig table method new different such also first where these been two all one both when only system systems using et al " +
  "研究 工作 提出 方法 一种 通过 基于 论文 技术 以及 可以 设计 哪些 如何 什么 之间 关系" ).split(" "));

// Keep the actual words for inspection and subsequent exact-match retrieval.
export function words(text: string) {
  return (text.normalize("NFKC").toLowerCase().match(/[a-z][a-z0-9]{2,}|[\u3400-\u9fff]+/g) || [])
    .flatMap(w => /^[\u3400-\u9fff]/.test(w) ? Array.from({length: w.length - 1}, (_, i) => w.slice(i, i+2)) : [w])
    .filter(w => !stop.has(w) && w.length <= 48);
}
function features(text: string) {
  const tokens = words(text), counts = new Map<string, number>();
  function add(key: string) { counts.set(key, (counts.get(key) || 0) + 1); }
  tokens.forEach((w,i) => {
    add(w);
    if (i && /^[a-z]/.test(w) && /^[a-z]/.test(tokens[i-1])) add(`${tokens[i-1]} ${w}`);
  });
  return counts;
}
function profile(p: Paper, body: string) {
  const terms = new Map<string, number>();
  function take(text: string, weight: number, min: number, limit: number) {
    const norm = text.normalize("NFKC").toLowerCase().replace(/\s+/g, " ");
    const candidates = [...features(norm)].filter(([term, count]) => count >= min && (!term.includes(" ") || norm.includes(term)));
    for (const [term, count] of candidates.sort((a,b) => b[1]-a[1]).slice(0,limit)) {
      if (!terms.has(term)) terms.set(term, weight * (term.includes(" ") ? 1.35 : 1) * Math.min(1.4, 1+Math.log(count/min)/4));
    }
  }
  take(p.title, 3, 1, 60);
  take(p.abstract || "", 1.25, 1, 36);
  take(body, 1, 3, 36);
  return terms;
}

// Only explicit, unambiguous numeric groups in the *same document* count.
// A long survey bibliography alone must never turn the graph into a clique.
function mentions(p: Paper, refs: Reference[], record: (x: string, y: string, c: Context) => void) {
  for (const doc of p.docs) {
    const cited = refs.filter(r => r.doc === doc.id);
    if (!cited.length) continue;
    const ids = new Map(cited.map(r => [r.block,r.to]));
    const numbers = new Map<number, string | undefined>();
    for (const b of doc.blocks) {
      if (b.kind !== "reference") continue;
      const n = /^\s*(?:\[(\d{1,4})\]|(\d{1,4})[.)]\s)/.exec(b.en);
      if (!n) continue;
      const key = Number(n[1] || n[2]);
      numbers.set(key, numbers.has(key) ? undefined : ids.get(b.id));
    }
    for (const b of doc.blocks) {
      if (b.kind !== "text" || !b.en) continue;
      for (const hit of b.en.matchAll(/\[(\d{1,4}(?:\s*[,，;–—-]\s*\d{1,4}){0,7})\]/g)) {
        const nums = new Set<number>();
        let valid = true;
        for (const group of hit[1].split(/[,，;]/)) {
          const [start,end=start,extra] = group.split(/[–—-]/).map(Number);
          if (extra!==undefined) { valid=false; break; }
          if (!start || end < start || end-start >= 8) { valid = false; break; }
          for (let n=start; n<=end; n++) nums.add(n);
        }
        if (!valid || nums.size > 8) continue;
        const found = [...new Set([...nums].map(n => numbers.get(n)).filter((id): id is string => !!id))];
        const at = hit.index!;
        const context = {pid:p.id,doc:doc.id,block:b.id,marker:hit[0],text:b.en.slice(Math.max(0,at-200),at+hit[0].length+135)};
        for (const r of cited) if (!r.mention && found.includes(r.to)) r.mention=context;
        found.forEach((id,i) => found.slice(i+1).forEach(to => record(id,to,context)));
      }
    }
  }
}

export async function buildGraph(papers: Paper[], active: () => boolean) {
  const {edges: refs} = await api<{edges: Reference[]}>("research/inspect", {ids:papers.map(p=>p.id)});
  const index = new Map<string, Edge>();
  function edge(a: string, b: string) {
    const key = pair(a,b);
    let e = index.get(key);
    if (!e) { e = {a,b,key,refs:[],contexts:[],terms:[],score:0}; index.set(key,e); }
    return e;
  }
  for (const r of refs) edge(r.from,r.to).refs.push(r);
  const profiles = new Map<string, Map<string,number>>();
  const full = papers.filter(p=>main(p) || refs.some(r=>r.from===p.id));
  for (let i=0; i<full.length && active(); i+=4) {
    await Promise.all(full.slice(i,i+4).map(async p => {
      const detail = await api<Paper>(`papers/${p.id}`);
      if (!active()) return;
      if (main(detail)?.id !== main(p)?.id) throw Error("正文版本已变化，请重新打开地图。");
      mentions(detail,refs.filter(r=>r.from===p.id),(x,y,c) => {
        const list = edge(x,y).contexts;
        if (list.length < 4 && !list.some(a=>a.doc===c.doc && a.block===c.block && a.marker===c.marker)) list.push(c);
      });
      const body = main(detail)?.blocks.filter(b=>b.kind === "text").map(b=>b.en).join("\n").slice(0,60000) || "";
      profiles.set(p.id,profile(p,body));
    }));
  }
  const vectors = papers.map(p=>profiles.get(p.id) || profile(p,""));
  const df = new Map<string,number>();
  for (const v of vectors) for (const w of v.keys()) df.set(w,(df.get(w) || 0)+1);
  const norms = vectors.map(v=> {
    for (const [term,tf] of v) v.set(term,tf * (1+Math.log((papers.length+1)/(df.get(term)!+1))));
    return Math.hypot(...v.values()) || 1;
  });
  const candidates: {a:string; b:string; terms:string[]; score:number}[] = [];
  vectors.forEach((v,i)=> {
    for (let j=i+1; j<vectors.length; j++) {
      const common = [...v.keys()].filter(w=>vectors[j].has(w));
      if (common.length < 2) continue;
      const product = (w:string) => v.get(w)! * vectors[j].get(w)!;
      const score = common.reduce((sum,w)=>sum+product(w),0)/(norms[i]*norms[j]);
      if (score < .105) continue;
      const terms: string[] = [];
      for (const w of common.sort((x,y)=>product(y)-product(x))) {
        if (!terms.some(t=>t.split(" ").includes(w))) terms.push(w);
      }
      candidates.push({a:papers[i].id,b:papers[j].id,terms:terms.slice(0,5),score});
    }
  });
  // Bound visual noise: at most four topic neighbours at either end.
  const degree = new Map<string,number>();
  for (const {a,b,terms,score} of candidates.sort((x,y)=>y.score-x.score)) {
    if ((degree.get(a)||0)>=4 || (degree.get(b)||0)>=4) continue;
    Object.assign(edge(a,b),{terms,score});
    for (const id of [a,b]) degree.set(id,(degree.get(id)||0)+1);
  }
  return [...index.values()];
}

export function links(edges:Edge[], visible:Set<Kind>): Link[] {
  return edges.flatMap(e => {
    const kind = visible.has("cite") && e.refs.length ? "cite" : visible.has("together") && e.contexts.length ? "together" :
      visible.has("topic") && e.terms.length ? "topic" : undefined;
    return kind ? [{...e, kind, refs: visible.has("cite") ? e.refs : [],
      contexts: visible.has("together") ? e.contexts : [], terms: visible.has("topic") ? e.terms : []}] : [];
  });
}
export function shortest(edges:Edge[], start:string, end:string) {
  if (!end || !start) return [];
  const seen = new Set([start]), queue = [[start]];
  for (const path of queue) {
    const last = path.at(-1)!;
    if (last === end) return path;
    for (const e of edges) {
      if (!touches(e,last)) continue;
      const next = other(e,last);
      if (!seen.has(next)) { seen.add(next); queue.push([...path,next]); }
    }
  }
  return [];
}
