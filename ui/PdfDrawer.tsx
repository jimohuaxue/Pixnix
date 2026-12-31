import { useLayoutEffect, useMemo, useRef, useState, type RefObject } from "react";
import { ArrowUpRight, ChevronLeft, ChevronRight, Minus, Plus, Link2, Unlink } from "lucide-react";
import type { Doc } from "./core";
import Split from "./Split";
import { usePdfPan } from "./usePdfPan";
import "./pdf-drawer.css";

type Props = {
  doc: Doc;
  view: RefObject<HTMLDivElement | null>;
  anchors?: Record<string, number[]>;
  figures?: { block: string; region: number[] }[];
  jump: (id: string, flash?: boolean) => void;
};

export default function PdfDrawer({ doc, view, anchors, figures, jump }: Props) {
  const sheet = useRef<HTMLDivElement>(null);
  usePdfPan(sheet);
  const pages = useMemo(() => {
    const first = new Map<number, string>();
    const byId = new Map<string, number>();
    for (const b of doc.blocks) {
      if (!b.page || b.page < 1 || b.page > doc.pages) continue;
      if (!first.has(b.page)) first.set(b.page, b.id);
      byId.set(b.id, b.page);
    }
    return { first, byId };
  }, [doc.blocks, doc.pages]);
  const [linked, link] = useState(() => pages.first.size > 0);
  const [position, locate] = useState({ page: 1, block: "" });
  const [scale, zoom] = useState<number>();
  const [fit, setFit] = useState(100);
  const [failed, fail] = useState(false);
  const { page, block } = position;
  const figure = figures?.find(f => f.block === block)?.region;
  const region = figure ?? anchors?.[block];
  const percent = scale ?? (figure ? fit : 100);
  const src = `/api/docs/${doc.id}/page/${page}`;

  useLayoutEffect(() => {
    const text = view.current;
    if (!text || !linked) return;
    // Match the top readable block, not a percentage of the document:
    // a two-column page and its translation can have very different heights.
    const items = Array.from(text.querySelectorAll<HTMLElement>("[data-item]"))
      .filter(el => pages.byId.has(el.dataset.item!) && !el.closest("details"));
    let timer = 0;
    function follow() {
      const top = text!.getBoundingClientRect().top + 24;
      const el = items.find(item => item.getBoundingClientRect().bottom > top);
      const id = el?.dataset.item;
      if (id) locate(prev => prev.block === id ? prev : { page: pages.byId.get(id)!, block: id });
    }
    function schedule() {
      clearTimeout(timer);
      timer = window.setTimeout(follow, 100);
    }
    follow();
    text.addEventListener("scroll", schedule);
    const observer = new ResizeObserver(schedule);
    if (text.firstElementChild) observer.observe(text.firstElementChild);
    return () => {
      clearTimeout(timer);
      text.removeEventListener("scroll", schedule);
      observer.disconnect();
    };
  }, [view, linked, pages]);

  function turn(n: number) {
    const id = pages.first.get(n);
    if (linked && id) jump(id, false);
    if (!id) link(false);
    locate({ page: n, block: linked && id ? id : "" });
  }
  function center() {
    const el = sheet.current;
    const img = el?.querySelector("img");
    if (!el || !img?.naturalHeight) return;
    const [x, y, right, bottom] = region ?? [0, 0, 1, 0];
    if (figure && scale === undefined) {
      // Fit the complete diagram, including its vector labels, in the drawer.
      const width = (el.clientHeight - 18) * img.naturalWidth / (img.naturalHeight * (bottom - y));
      setFit(Math.max(10, Math.min(100, Math.floor(100 * width / Math.min(el.clientWidth, 1000)))));
    }
    el.scrollLeft = ((x + right) * el.scrollWidth - el.clientWidth) / 2;
    const middle = ((y + bottom) * img.height - el.clientHeight) / 2;
    el.scrollTop = figure ? middle : Math.min(y * img.height - 12, middle);
  }
  useLayoutEffect(() => { fail(false); }, [src]);
  useLayoutEffect(() => {
    const sheetEl = sheet.current!;
    center();
    const observer = new ResizeObserver(center);
    observer.observe(sheetEl);
    return () => observer.disconnect();
  }, [src, region, percent, scale]);

  return (
    <section className="pdfDrawer" id="pdf-comparison" aria-label="原版 PDF 对照">
      <div className="row pdfControls">
        <b>原版 PDF</b>
        <button title="上一页" disabled={page <= 1} onClick={() => turn(page - 1)}><ChevronLeft /></button>
        <select aria-label="原版 PDF 页码" value={page} onChange={e => turn(Number(e.target.value))}>
          {Array.from({ length: doc.pages }, (_, i) => <option key={i} value={i+1}>{i+1} / {doc.pages}</option>)}
        </select>
        <button title="下一页" disabled={page >= doc.pages} onClick={() => turn(page + 1)}><ChevronRight /></button>
        {pages.first.size > 0 && (
          <button aria-pressed={linked} className={linked ? "active" : ""}
            title={linked ? "停止跟随正文" : "跟随正文定位原页"}
            onClick={() => { link(!linked); if (linked) locate({ page, block: "" }); }}>
            {linked ? <Link2 /> : <Unlink />}<span>联动</span>
          </button>
        )}
        <div className="grow" />
        <button title="缩小原页" disabled={percent <= 25} onClick={() => zoom(Math.max(25, percent - 25))}><Minus /></button>
        <button className="pdfZoom" title="恢复自动缩放" onClick={() => zoom(undefined)}>{percent}%</button>
        <button title="放大原页" disabled={percent >= 250} onClick={() => zoom(Math.min(250, percent + 25))}><Plus /></button>
        <a className="button" title="在新标签页打开原件" href={`/api/docs/${doc.id}/file#page=${page}`} target="_blank" rel="noreferrer"><ArrowUpRight /></a>
      </div>
      <div className="pdfSheet scroll" ref={sheet} tabIndex={0}>
        {failed ? (
          <div className="row pdfFailure" role="alert">原页加载失败<button className="link" onClick={() => fail(false)}>重试</button></div>
        ) : (
          <img key={src} src={src} alt={`原版 PDF 第 ${page} 页`} draggable={false}
            style={{ width: `min(${percent}%, ${10 * percent}px)` }} onLoad={center} onError={() => fail(true)} />
        )}
      </div>
      <Split name="pdf" />
    </section>
  );
}
