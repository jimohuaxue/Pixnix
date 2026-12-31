import { useEffect, useMemo, useState } from "react";
import { api, fail, type Doc } from "./core";
import { CopyButton, type Saved } from "./Vision";
import { Text, type MathSpan } from "./Text";
import "./reflow.css";

type Area = { block: string; page: number; region: number[] };
type Figure = Area & { labels?: string[] };
type Equation = Area & { blocks: string[]; number: string; parts?: {block:string; text:string}[] };
type Plan = { order: string[]; figures: Figure[]; equations: Equation[]; anchors?: Record<string, number[]> };
type MathTool = { revised: boolean; index: number; page: number; number: string; latex?: string; inline: boolean; saved?: Saved };
const prefKey = (id: string) => "pixnix:raw:" + id;

export function useReflow(source?: Doc, enabled = true) {
  const id = enabled && source?.filename.toLowerCase().endsWith('.pdf') && source.blocks.some(b => b.page) ? source.id : '';
  const [result, load] = useState<{id:string; data?:Plan; error?:string}>();
  const [raw, setRaw] = useState(() => !!id && localStorage.getItem(prefKey(id)) === '1');
  useEffect(() => {
    if (!id) return;
    let cancelled = false;
    setRaw(localStorage.getItem(prefKey(id)) === '1');
    api<Plan>(`docs/${id}/layout`).then(data => {
      if (!cancelled) load({id, data});
    }).catch(e => { if (!cancelled) load({id, error:fail(e)}) });
    return () => { cancelled = true };
  }, [id]);
  function toggle() {
    localStorage.setItem(prefKey(id), raw ? '0' : '1');
    setRaw(!raw);
  }
  const current = id && result?.id === id ? result : undefined;
  const data = current?.data;
  const doc = useMemo(() => {
    if (!data || raw || !source) return source;
    const blocks = new Map(source.blocks.map(b => [b.id,b]));
    const paired = new Map(data.figures.map((f, i) => [f.block, `figure/${i}`]));
    const ordered = [];
    for (const key of data.order) {
      const b = blocks.get(key);
      if (!b) continue;
      blocks.delete(key);
      const crop = paired.get(key);
      ordered.push(crop ? {...b, crop, kind:'figure'} : b);
    }
    return {...source, blocks: [...ordered, ...blocks.values()]};
  }, [source, data, raw]);
  const fragments = useMemo(() => new Set(data?.equations.flatMap(x => x.blocks)), [data]);
  return {doc, raw, toggle, mapped:!!id, error:current?.error, loading:!!id && !current,
    data:raw ? undefined : data, anchors:data?.anchors, fragments};
}

// Group labels for display only. Preserve the document index, all text offsets,
// and the original IDs used by search, notes, translation and chat.
export function figureLabels(doc: Doc | undefined, plan: Plan | undefined) {
  const groups = new Map<string, number[]>();
  const grouped = new Set<string>();
  if (doc && plan) {
    const indices = new Map(doc.blocks.map((b, i) => [b.id, i]));
    for (const figure of plan.figures) {
      if (!indices.has(figure.block)) continue;
      const members: number[] = [];
      for (const id of figure.labels ?? []) {
        const i = indices.get(id);
        if (i === undefined || grouped.has(id)) continue;
        const b = doc.blocks[i];
        if (b.kind !== "text" || b.img || b.crop || b.page !== figure.page) continue;
        members.push(i);
        grouped.add(id);
      }
      if (members.length) groups.set(figure.block, members);
    }
  }
  return { groups, grouped };
}

function matches(area: Area, saved: Saved) {
  if (area.page !== saved.page) return false;
  const [x,y,r,b] = area.region;
  const [left,top,right,bottom] = saved.region;
  return (x+r)/2 >= left && (x+r)/2 <= right && (y+b)/2 >= top && (y+b)/2 <= bottom;
}

const tag = (text: string) => text.match(/\\tag\*?\s*\{\s*\(?([^{}()]+?)\)?\s*\}/)?.[1];

function translatedFormula(zh: string, eq: Equation, equations: Equation[]) {
  const displays = zh.match(/\$\$[\s\S]+?\$\$|\\\[[\s\S]+?(?<!\\)\\\]/g) ?? [];
  const tagged = displays.filter(t => eq.number && tag(t) === eq.number);
  if (tagged.length === 1) return tagged[0];
  if (displays.length === 1 && !tag(displays[0]) && equations.filter(e => e.block === eq.block).length === 1)
    return displays[0];
}

// Keep page scans available for review even when a specific formula cannot be placed.
export function placeMath(doc: Doc | undefined, plan: Plan | undefined, items: Saved[]) {
  const byBlock = new Map<string, Saved[]>();
  const unplaced = new Map<number, Saved[]>();
  const first = new Map<number, string>();
  const assigned = new Map<Equation, Saved>();
  const spans = new Map<string, MathSpan[]>();
  const tools = new Map<string, MathTool[]>();
  const hidden = new Set<string>();
  const blocks = new Map(doc?.blocks.map(b => [b.id, b]));
  for (const b of blocks.values()) if (b.page && !first.has(b.page)) first.set(b.page, b.id);
  const equations = plan?.equations ?? [];
  for (const item of items) {
    const parts = item.text.match(/\$\$[\s\S]*?\$\$/g) ?? [item.text];
    const onPage = equations.filter(eq => matches(eq, item));
    parts.forEach((text, i) => {
      const number = tag(text);
      const candidates = number ? onPage.filter(eq => eq.number === number) : onPage;
      const target = candidates.length === 1 && (number || (parts.length === 1 && item.region.join() !== '0,0,1,1'))
        ? candidates[0] : undefined;
      const part = {...item, text, id:`${item.id}-${i}`};
      if (target?.parts?.length) {
        const prev = assigned.get(target);
        if (!prev || (prev.review && !part.review)) assigned.set(target, part);
        return;
      }
      const block = target?.block ?? first.get(item.page);
      if (target) assigned.set(target, part);
      if (block) byBlock.set(block, [...(byBlock.get(block) ?? []), part]);
      else unplaced.set(item.page, [...(unplaced.get(item.page) ?? []), part]);
    });
  }
  function insert(key: string, lang: 'en' | 'zh', original: string, latex: string) {
    const source = blocks.get(key)?.[lang] || '';
    const at = original ? source.indexOf(original) : source.length;
    if (at < 0 || (original && source.indexOf(original, at + 1) !== -1)) return false;
    const id = lang + ':' + key;
    const list = spans.get(id) ?? [];
    list.push({at, original, latex});
    spans.set(id, list.sort((a, b) => a.at - b.at));
    return true;
  }
  let missing = 0;
  equations.forEach((eq, index) => {
    const block = blocks.get(eq.block);
    if (!block) return;
    const saved = assigned.get(eq);
    if (!eq.parts?.length && saved) {
      eq.blocks.forEach(k => hidden.add(k));
      return;
    }
    const translated = translatedFormula(block.zh, eq, equations);
    let latex = saved?.text || (doc?.part === 'revision' ? eq.parts?.[0]?.text : translated);
    if (latex && eq.number && !tag(latex)) latex = `$$${latex.slice(2,-2)}\\tag{${eq.number}}$$`;
    const standalone = eq.blocks.includes(block.id);
    let inline = false;
    if (latex && eq.parts?.length) {
      if (!standalone) {
        inline = insert(block.id, 'en', eq.parts[0].text, latex);
        if (translated) insert(block.id, 'zh', translated, latex);
        else if (block.zh && !insert(block.id, 'zh', eq.parts[0].text, latex)) {
          // Never discard translated prose whose source span is uncertain.
          insert(block.id, 'zh', '', latex);
        }
      }
      for (const part of eq.parts.slice(1)) {
        if (eq.blocks.includes(part.block)) continue;
        insert(part.block, 'en', part.text, '');
        insert(part.block, 'zh', part.text, '');
      }
      for (const key of eq.blocks) {
        const b = blocks.get(key);
        if (b && (!b.zh || b.zh.trim() === b.en.trim() || b.zh === translated)) hidden.add(key);
      }
    }
    if (!latex) missing++;
    const tool = {index, page:eq.page, number:eq.number, latex, inline, saved, revised:doc?.part === 'revision'};
    tools.set(block.id, [...(tools.get(block.id) ?? []), tool]);
  });
  return {byBlock, unplaced:Array.from(unplaced.values()), spans, tools, hidden, missing};
}

export function EquationTools({ entries, busy, run, open }: {
  entries: MathTool[]; busy: boolean; run: (index: number) => void; open: (page: number) => void;
}) {
  return <>{entries.map(eq => {
    const label = eq.number ? `公式 (${eq.number})` : '公式';
    return <div className="equationText" key={eq.index}>
      {eq.latex && !eq.inline && <div className="mathResult"><Text value={eq.latex} /></div>}
      <div className="row wrap tight">
        {eq.latex ? <>
          <small>{label} · {eq.saved ? eq.saved.review ? 'AI 待校对' : '已校对' : eq.revised ? '校订版' : '取自译文 · 待核对'}</small>
          <CopyButton text={eq.latex} />
        </> : <button className="link" disabled={busy} onClick={() => run(eq.index)}>AI 排版{label}</button>}
        <button onClick={() => open(eq.page)}>查看公式原页</button>
      </div>
    </div>;
  })}</>;
}
