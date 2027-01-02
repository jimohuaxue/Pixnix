import { useLayoutEffect, useRef, useState } from "react";
import type { Block } from "./core";

export type Position = { block:string; offset:number };
export type Chapter = { start:number; title:string };
export function chapterOf(index:Chapter[], at:number) {
  const next = index.findIndex(s => s.start > at);
  return Math.max(0, (next < 0 ? index.length : next) - 1);
}
function resume(key:string): Position | undefined {
  try {
    const p = JSON.parse(localStorage.getItem(key) || "null");
    if (typeof p?.block === "string" && Number.isFinite(p.offset) && p.offset >= 0 && p.offset <= 1) return p;
  } catch { /* Ignore a stale position. */ }
}
function fragment(el: HTMLElement, offset: number) {
  const rects = el.getClientRects();
  return rects[Math.min(rects.length-1, Math.floor(offset * rects.length))] || el.getBoundingClientRect();
}

// Only the current chapter is mounted. CSS flows the same text into one or two
// columns; the stride includes the gutter after the last visible column.
export function useBookPages({ pid, did, blocks, index, comic, layout, anchor, resumeEnabled, typography, zoom }: {
  pid:string; did:string; blocks:Block[]; index:Chapter[]; comic:boolean; layout:string;
  anchor:string; resumeEnabled:boolean; typography:object; zoom:number;
}) {
  const key = "book-position:" + did;
  const view = useRef<HTMLElement>(null);
  const [entry] = useState(() => {
    const saved = resumeEnabled ? resume(key) : undefined;
    return anchor && anchor !== saved?.block ? {block:anchor,offset:0} : saved;
  });
  const position = useRef(entry);
  const [section, setSection] = useState(() => chapterOf(index, blocks.findIndex(b=>b.id===entry?.block)));
  const [width, measure] = useState(0);
  const [page, setPage] = useState(0);
  const [pages, count] = useState(1);
  const [progress, setProgress] = useState(0);
  const stride = useRef(0);
  const last = useRef(false);
  const paged = !comic && layout !== "scroll";
  const columns = (layout === "spread" && width >= 700) || (paged && layout === "auto" && width >= 950) ? 2 : 1;
  const step = comic ? columns : 1;
  const start = index[section].start, end = index[section + step]?.start ?? blocks.length;
  const nodes = () => Array.from(view.current!.querySelectorAll<HTMLElement>("[data-book-block]"));

  function track(keep?: Position) {
    const pane = view.current!;
    const box = pane.getBoundingClientRect();
    let current: Position | undefined;
    if (comic) current = {block:blocks[start].id, offset:0};
    else for (const node of nodes()) {
      const parts = Array.from(node.getClientRects());
      const i = parts.findIndex(r => r.right > box.left+1 && r.left < box.right-1 && r.bottom > box.top+1 && r.top < box.bottom-1);
      if (i < 0) continue;
      const rect = parts[i];
      current = {block:node.dataset.bookBlock!, offset:paged ? i/parts.length : Math.max(0,(box.top-rect.top)/Math.max(1,rect.height))};
      break;
    }
    if (!current) return;
    // A reflow can put the same paragraph in the middle of a spread. Keep its
    // anchor rather than drifting to the first line on every font/size change.
    if (keep && !comic && paged) {
      const target = nodes().find(el=>el.dataset.bookBlock === keep.block);
      if (target) {
        const rect = fragment(target, keep.offset);
        if (rect.right > box.left + 1 && rect.left < box.right - 1) current = keep;
      }
    }
    position.current = current;
    const extent = pane.scrollHeight - pane.clientHeight;
    const screen = paged ? Math.round(pane.scrollLeft / stride.current) : 0;
    const total = paged ? Math.max(1,Math.ceil((pane.scrollWidth - 1) / stride.current)) : 1;
    setPage(screen); count(total);
    const fraction = paged ? (screen + 1) / total : pane.scrollTop >= extent-1 ? 1 : pane.scrollTop / extent;
    const read = comic ? Math.min(1,(section + step)/index.length) : (start + (end-start)*fraction) / blocks.length;
    const percent = read >= 1 ? 100 : Math.min(99,Math.round(100*read));
    setProgress(percent);
    if (resumeEnabled) {
      localStorage.setItem(key,JSON.stringify(current));
      localStorage.setItem("book-progress:" + did,String(percent));
    }
  }
  function restore() {
    const pane = view.current!;
    const area = pane.firstElementChild as HTMLElement;
    const box = pane.getBoundingClientRect();
    const p = position.current;
    const node = p && nodes().find(el=>el.dataset.bookBlock===p.block);
    if (paged) {
      const gap = parseFloat(getComputedStyle(area).columnGap) || 0;
      const distance = pane.clientWidth + gap;
      stride.current = distance;
      // A final unpaired column still needs a full viewport after its left edge.
      area.style.removeProperty("--tail");
      const total = Math.max(1, Math.ceil((area.scrollWidth - 1) / distance));
      area.style.setProperty("--tail", `${(total-1)*distance}px`);
      const left = node && p ? fragment(node,p.offset).left - box.left + pane.scrollLeft : 0;
      const next = last.current ? total-1 : Math.max(0,Math.floor((left+1)/distance));
      pane.scrollLeft = next * distance;
      pane.scrollTop = 0;
    } else {
      pane.scrollLeft = (pane.scrollWidth - pane.clientWidth)/2;
      if (!comic && node && p) {
        const rect = node.getBoundingClientRect();
        pane.scrollTop += rect.top - box.top + rect.height*p.offset;
      } else pane.scrollTop = last.current && !comic ? pane.scrollHeight : 0;
    }
    last.current=false;
    track(p);
  }
  useLayoutEffect(() => {
    const pane = view.current!;
    if (resumeEnabled) localStorage.setItem("doc:"+pid,did);
    let active=true;
    const resize = () => {
      if (pane.clientWidth !== width) { measure(pane.clientWidth); return; }
      restore();
    };
    resize();
    const observer = new ResizeObserver(resize);
    observer.observe(pane);
    observer.observe(pane.firstElementChild!);
    const ready = () => { if (active) resize(); };
    document.fonts.ready.then(ready);
    document.fonts.addEventListener("loadingdone",ready);
    return () => { active=false;observer.disconnect();document.fonts.removeEventListener("loadingdone",ready); };
  }, [start,width,columns,layout,typography,zoom,resumeEnabled,index]);

  function go(n:number, pos?:Position, tail=false) {
    if (n < 0 || n >= index.length) return;
    last.current=tail;
    position.current=pos;
    if (section === n) restore();
    else setSection(n);
    view.current?.focus({preventScroll:true});
  }
  function jump(block:string, offset=0) {
    const i=blocks.findIndex(b=>b.id===block);
    if (i>=0) go(chapterOf(index,i),{block,offset});
  }
  function turn(direction:1|-1) {
    const pane=view.current!;
    if (paged && page+direction>=0 && page+direction<pages) {
      pane.scrollLeft = (page+direction)*stride.current;
      track();
    } else if (!comic && !paged && (direction>0 ? pane.scrollTop+pane.clientHeight<pane.scrollHeight-2 : pane.scrollTop>1)) {
      pane.scrollBy(0,direction*pane.clientHeight*.9);
    } else if (direction > 0 || section > 0) go(Math.max(0,section+direction*step),undefined,direction<0);
  }
  const onScroll = () => {
    if (!paged) track();
    else if (stride.current && Math.abs(view.current!.scrollLeft - page * stride.current) > 1) track();
  };
  return {view,position,track:onScroll,restore,section,columns,paged,page,pages,progress,start,end,step,go,jump,turn};
}
