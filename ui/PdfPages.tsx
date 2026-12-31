import { useEffect, useLayoutEffect, useRef, useState, type PointerEvent, type RefObject } from 'react';
import type { PDFDocumentProxy, PDFPageProxy, RenderTask, TextLayer } from 'pdfjs-dist';
import worker from 'pdfjs-dist/build/pdf.worker.min.mjs?url';
import { Busy, type Block, type Doc, type Mark, type PdfBox } from './core';
import { usePdfPan } from './usePdfPan';
import './pdf-pages.css';

export type Destination = { page: number; snippet?: string; region?: PdfBox | null; offset?: number };
export type Clip = { page: number; region: PdfBox };
export type Bookmarks = {id:string; items:Block[]};
async function bookmarks(pdf:PDFDocumentProxy, doc:Doc) {
  const items:Block[]=[];
  const tree = await pdf.getOutline();
  async function walk(nodes:typeof tree, level:number) {
    for (const node of nodes || []) {
      if (items.length>=1000 || level>12) return;
      try {
        const dest = typeof node.dest==='string' ? await pdf.getDestination(node.dest) : node.dest;
        if (dest?.length) {
          const page = 1 + (typeof dest[0]==='number' ? dest[0] : await pdf.getPageIndex(dest[0]));
          const en = node.title.replace(/tnqx2013;/gi,'–').trim();
          if (en && page>=1 && page<=pdf.numPages) items.push({id:`bookmark-${items.length}`, en, zh:'', level, kind:'heading', label:en, page});
        }
      } catch { /* Invalid destinations don't prevent reading the rest of the outline. */ }
      if (node.items?.length) await walk(node.items, level+1);
    }
  }
  await walk(tree,1);
  return {id:doc.id,items};
}
const normalize = (s: string) => s.normalize('NFKC').toLowerCase().replace(/[\s\u00ad-]/g, '');

export function pdfChoice(doc: Doc): {mark: Mark; x: number; y: number; offset?: number} | undefined {
  const s = window.getSelection();
  if (!s?.rangeCount || s.isCollapsed) return;
  const range = s.getRangeAt(0), node = range.commonAncestorContainer;
  const layer = (node instanceof Element ? node : node.parentElement)?.closest('.textLayer');
  const page = Number(layer?.parentElement?.dataset.pdfPage);
  const quote = s.toString().trim();
  if (!layer || !page || !quote) return;
  const candidates = doc.blocks.filter(b => b.page === page);
  const b = candidates.find(b => b.en.includes(quote)) || candidates[0] || doc.blocks[0];
  if (!b) return;
  const start = b.en.indexOf(quote);
  const bounds = layer.parentElement!.getBoundingClientRect();
  const clamp = (v:number)=>Math.max(0, Math.min(1,v));
  const pdfRects = [...range.getClientRects()].filter(r=>r.width>0 && r.height>0).map((r):PdfBox=>[
    clamp((r.left-bounds.left)/bounds.width),clamp((r.top-bounds.top)/bounds.height),
    clamp((r.right-bounds.left)/bounds.width),clamp((r.bottom-bounds.top)/bounds.height),
  ]);
  const mark: Mark = {pdfPage:page, pdfRects, block:b.id, side:'en', quote, text:'', color:'gold',
    start: Math.max(start,0), end:start < 0 ? 0 : start + quote.length};
  const rect = range.getBoundingClientRect();
  const prefix = range.cloneRange();
  prefix.selectNodeContents(layer);
  prefix.setEnd(range.startContainer, range.startOffset);
  return {mark, offset: normalize(prefix.toString()).length,
    x:rect.left + rect.width/2, y:rect.top > 95 ? rect.top - 57 : rect.bottom + 7};
}

// Map a short citation through PDF.js runs. The transparent layer stays selectable.
function highlight(layer: HTMLElement, snippet: string, offset?: number) {
  const spans = [...layer.querySelectorAll('span')];
  const runs = spans.map(s => normalize(s.textContent || ''));
  const text = runs.join('');
  const key = normalize(snippet);
  if (!key) return;
  const start = offset !== undefined && text.startsWith(key, offset) ? offset : text.indexOf(key);
  if (start < 0) return;
  let at = 0;
  for (const [i, run] of runs.entries()) {
    if (at < start + key.length && at + run.length > start) spans[i].classList.add('pdfHit');
    at += run.length;
  }
  return layer.querySelector<HTMLElement>('.pdfHit');
}

function position(e: PointerEvent<HTMLDivElement>) {
  const r = e.currentTarget.getBoundingClientRect();
  const clamp = (n:number) => Math.max(0, Math.min(1,n));
  return [clamp((e.clientX-r.left)/r.width), clamp((e.clientY-r.top)/r.height)];
}
function box(a: number[], b: number[]): PdfBox {
  return [Math.min(a[0],b[0]),Math.min(a[1],b[1]),Math.max(a[0],b[0]),Math.max(a[1],b[1])];
}

function Sheet({pdf, number, width, target, mark, drawing, clip, url, notes, edit}: {
  notes: Mark[]; edit:(m:Mark)=>void;
  pdf:PDFDocumentProxy; number:number; width:number; target?: Destination; mark?:PdfBox;
  drawing:boolean; clip:(c: Clip)=>void; url:string;
}) {
  const sheet = useRef<HTMLDivElement>(null), layer = useRef<HTMLDivElement>(null);
  const [near, show] = useState(false), [source, load] = useState<PDFPageProxy>();
  const [ready, render] = useState(0), [failed, fail] = useState(false);
  const located = useRef<Destination | undefined>(undefined);
  const origin = useRef<number[] | null>(null);
  const [drag, draw] = useState<PdfBox>();
  useEffect(() => {
    const observer = new IntersectionObserver(([entry]) => show(entry.isIntersecting), {rootMargin:'650px 0px'});
    observer.observe(sheet.current!);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    if (!near || source) return;
    let active = true;
    pdf.getPage(number).then(p => { if (active) load(p) }).catch(() => { if (active) fail(true) });
    return () => {active = false};
  }, [pdf, near, source, number]);
  const original = source?.getViewport({scale:1});
  useEffect(() => {
    if (!near || !width || !source || !layer.current) return;
    const root = layer.current;
    let task: RenderTask | undefined, text: TextLayer | undefined, cancelled = false;
    const canvas = document.createElement('canvas');
    async function paint(p: PDFPageProxy) {
      const {TextLayer} = await import('pdfjs-dist');
      if (cancelled) return;
      const scale = width / p.getViewport({scale:1}).width;
      const viewport = p.getViewport({scale});
      const dpr = Math.min(2, Math.max(1.5, devicePixelRatio), Math.sqrt(12e6 / (width * viewport.height)));
      canvas.width = Math.ceil(width * dpr);
      canvas.height = Math.ceil(viewport.height * dpr);
      task = p.render({canvas, viewport, transform:[dpr,0,0,dpr,0,0]});
      root.style.setProperty('--total-scale-factor', String(scale * p.userUnit));
      text = new TextLayer({container:root, viewport, textContentSource:p.streamTextContent()});
      await Promise.all([task.promise, text.render()]);
      if (cancelled) return;
      root.before(canvas);
      render(v=>v+1);
    }
    paint(source).catch(()=>{if (!cancelled) fail(true)});
    return () => {
      cancelled = true;
      task?.cancel(); text?.cancel(); canvas.remove(); canvas.width = canvas.height = 0;
      root.replaceChildren();
      // A virtualized page can keep the old PDF.js dimensions after resizing.
      root.removeAttribute('style');
    };
  }, [near, width, source]);
  useLayoutEffect(() => {
    const el = layer.current;
    if (!el) return;
    el.querySelectorAll('.pdfHit').forEach(n=>n.classList.remove('pdfHit'));
    if (!target || !near || !ready) return;
    const hit = target.snippet ? highlight(el, target.snippet, target.offset) : target.region ? sheet.current?.querySelector('.pdfRect') : null;
    if (hit && located.current!==target) {
      located.current=target;
      const viewport=sheet.current!.closest('.viewport')!;
      const rect=viewport.getBoundingClientRect(), pageTop=sheet.current!.getBoundingClientRect().top;
      const center=Math.min(rect.height/2,hit.getBoundingClientRect().top-pageTop+8);
      viewport.scrollTop+=hit.getBoundingClientRect().top-rect.top-center;
    }
  }, [target, near, ready]);
  useEffect(()=>{ if (!drawing) {origin.current=null;draw(undefined)} },[drawing]);
  const area = drag || mark || target?.region;
  return <div ref={sheet} className={'originalPage'+(drawing?' drawing':'')} data-pdf-page={number}
    role="group" aria-label={`PDF 第 ${number} 页`}
    style={{width, aspectRatio: original ? String(original.width / original.height) : '0.715'}}
    onPointerDown={e=>{
      if (!drawing || !e.isPrimary || e.button !== 0) return;
      e.preventDefault(); e.currentTarget.setPointerCapture(e.pointerId); origin.current = position(e);
    }}
    onPointerMove={e=>{if (origin.current && e.isPrimary) draw(box(origin.current, position(e)))}}
    onPointerCancel={()=>{origin.current=null;draw(undefined)}}
    onPointerUp={e=>{
      if (!origin.current || !e.isPrimary) return;
      const region = box(origin.current, position(e)); origin.current=null;draw(undefined);
      if (region[2]-region[0]>=.01 && region[3]-region[1]>=.01) clip({page:number,region});
    }}>
    {failed && near && <img src={`${url}/page/${number}`} alt={`第 ${number} 页 · 图片预览`} />}
    <div ref={layer} className="textLayer" hidden={failed || !near}/>
    {near && notes.map(n=>n.pdfRects?.map(([x,y,r,b],i)=><button key={n.id+':'+i} className={'pdfNote '+n.color}
      title={n.text || n.quote} aria-label="编辑 PDF 批注" onClick={()=>edit(n)}
      style={{left:x*100+'%',top:y*100+'%',width:(r-x)*100+'%',height:(b-y)*100+'%'}}/>))}
    {area && <div className="pdfRect" style={{left:area[0]*100+'%',top:area[1]*100+'%',width:(area[2]-area[0])*100+'%',height:(area[3]-area[1])*100+'%'}}/>}
  </div>;
}

export default function PdfPages({doc, view, dest, current, onPage, zoom, drawing, clip, onClip, onOutline, edit}: {
  onOutline:(bookmarks:Bookmarks)=>void; edit:(m:Mark)=>void;
  doc: Doc; view:RefObject<HTMLDivElement|null>; dest?:Destination; current:number; onPage:(n:number)=>void;
  zoom:number; drawing:boolean; clip?:Clip; onClip:(c:Clip)=>void;
}) {
  const [pdf, setPdf] = useState<PDFDocumentProxy>(), [error, fail] = useState(false);
  const [width, resize] = useState(0);
  const url = `/api/docs/${doc.id}`;
  const pages = useRef<HTMLDivElement>(null);
  const page = useRef(current);
  usePdfPan(view);
  page.current=current;
  useEffect(()=>{
    let cancelled=false, task:ReturnType<typeof import('pdfjs-dist').getDocument> | undefined;
    import('pdfjs-dist').then(async lib=>{
      if (cancelled) return;
      lib.GlobalWorkerOptions.workerSrc = worker;
      task=lib.getDocument({url:url+'/file', cMapUrl:'/pdfjs/cmaps/', cMapPacked:true,
        standardFontDataUrl:'/pdfjs/standard_fonts/', wasmUrl:'/pdfjs/wasm/', useWasm:false});
      const pdf=await task.promise;
      if (!cancelled) {
        setPdf(pdf);
        bookmarks(pdf,doc).then(tree=>{if (!cancelled) onOutline(tree)}).catch(()=>{});
      }
    }).catch(()=>{if (!cancelled) fail(true)});
    return ()=>{cancelled=true; void task?.destroy()};
  },[url]);
  // The viewport belongs to the parent; its ref is attached after child layout effects.
  useEffect(()=>{
    const parent = view.current!;
    const measure=()=>resize(Math.max(1,Math.floor((parent.clientWidth - 24) * zoom / 100)));
    const observer=new ResizeObserver(measure);
    observer.observe(parent);measure();
    return ()=>observer.disconnect();
  }, [view,zoom]);
  useLayoutEffect(()=>{
    if (!pdf || !width) return;
    const el=pages.current?.children[(dest?.page ?? page.current)-1];
    el?.scrollIntoView({block:'start',inline:'nearest'});
  },[dest,pdf]);
  useLayoutEffect(()=>{
    if (!pdf || !width) return;
    const parent=view.current!, list=pages.current!;
    const el=list.children[page.current-1];
    el?.scrollIntoView({block:'start',inline:'nearest'});
    let frame=0;
    const track=()=>{
      frame=0;
      const y=parent.getBoundingClientRect().top + Math.min(180,parent.clientHeight*.28);
      const end=parent.scrollTop>0 && parent.scrollTop+parent.clientHeight>=parent.scrollHeight-2;
      const i=end ? list.children.length-1 : Array.from(list.children).findIndex(s=>s.getBoundingClientRect().bottom > y);
      if (i>=0 && i+1!==page.current) onPage(i+1);
    };
    const schedule=()=>{if (!frame) frame=requestAnimationFrame(track)};
    parent.addEventListener('scroll',schedule);
    return ()=>{cancelAnimationFrame(frame);parent.removeEventListener('scroll',schedule)};
  },[pdf,width,view,onPage]);
  if (error) return <><div className="error">无法载入文字层，已切换为图片预览。</div>
    <img className="pdfpage" src={`${url}/page/${current}`} alt={`第 ${current} 页`}/></>;
  if (!pdf) return <Busy text="载入原版 PDF…"/>;
  return <div ref={pages} className="pdfStack">
    {Array.from({length:pdf.numPages},(_,i)=><Sheet key={i} pdf={pdf} number={i+1} width={width} url={url}
      target={dest?.page===i+1 ? dest : undefined} mark={clip?.page===i+1 ? clip.region : undefined}
      notes={doc.notes.filter(n=>n.pdfPage===i+1)} edit={edit} drawing={drawing} clip={onClip}/>)}
  </div>;
}
