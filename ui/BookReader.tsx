import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, ChevronLeft, ChevronRight, List, Minus, PanelsTopLeft, Plus, Settings } from "lucide-react";
import { useDesk, type Block, type Doc } from "./core";
import FigureViewer from "./FigureViewer";
import "./book-reader.css";

export const bookLimit = 150;
export type BookBlock = Block & { width?: number; height?: number };

export function isBook(doc?: Doc) {
  return !!doc?.blocks.length && /\.(epub|equb|mobi|cbz)$/i.test(doc.filename);
}

function isComic(doc: Doc) {
  let images = 0, chars = 0, paragraphs = 0;
  for (const b of doc.blocks) {
    if (b.img) images++;
    else if (b.kind === "text" && b.en.trim()) {
      paragraphs++;
      chars += b.en.length;
    }
  }
  return images > 0 && (/\.cbz$/i.test(doc.filename) || !paragraphs ||
    (images >= 3 && images >= paragraphs && chars < images * 100));
}

// Preserve the order of captions, headings and images. Each comic page includes
// the heading immediately preceding it, and any prose following the image.
function sections(blocks: Block[], comic: boolean) {
  const result: { start: number; title: string }[] = [];
  let heading = "", part = 0;
  blocks.forEach((b, i) => {
    if (comic) {
      if (b.kind === "heading") heading = b.en;
      if (b.img) {
        const start = result.length ? (blocks[i - 1]?.kind === "heading" ? i - 1 : i) : 0;
        const page = `第 ${result.length + 1} 页`;
        result.push({ start, title: heading ? `${page} · ${heading}` : page });
      }
      return;
    }
    if (b.kind === "heading") {
      heading = b.en || b.label;
      part = 0;
    } else if (i && i - result.at(-1)!.start < bookLimit) return;
    part++;
    const title = heading ? heading + (part > 1 ? ` · ${part}` : "") : `第 ${part} 节`;
    result.push({start: i, title});
  });
  return result;
}

type Position = { block: string; offset: number };

function resume(key: string): Position | undefined {
  try {
    const p = JSON.parse(localStorage.getItem(key) || "null");
    if (typeof p?.block === "string" && Number.isFinite(p.offset) && p.offset >= 0 && p.offset <= 1) return p;
  } catch { /* Ignore a stale bookmark. */ }
}

type Props = {
  pid: string;
  title: string;
  doc: Doc;
  anchor: string;
  regular: (block: string) => void;
};

export default function BookReader({ pid, title, doc, anchor, regular }: Props) {
  const { pop, prefs } = useDesk();
  const { blocks } = doc;
  const key = "book-position:" + doc.id;
  const comic = useMemo(() => isComic(doc), [blocks, doc.filename]);
  const index = useMemo(() => sections(blocks, comic), [blocks, comic]);
  const [entry] = useState(() => {
    const saved = prefs.resume ? resume(key) : undefined;
    return anchor && anchor !== saved?.block ? {block: anchor, offset: 0} : saved;
  });
  const [section, setSection] = useState(() => {
    const pos = blocks.findIndex(b => b.id === entry?.block);
    const next = index.findIndex(s => s.start > pos);
    return Math.max(0, (next < 0 ? index.length : next) - 1);
  });
  const start = index[section].start, end = index[section + 1]?.start ?? blocks.length;
  const [size, setSize] = useState(() => {
    const value = Number(localStorage.getItem("book-size"));
    return value >= 14 && value <= 32 ? value : prefs.size;
  });
  const [progress, setProgress] = useState(0);
  const [scale, zoom] = useState(100);
  const [image, enlarge] = useState("");
  const view = useRef<HTMLElement>(null);
  const position = useRef(entry);

  function track() {
    const pane = view.current!;
    const top = pane.getBoundingClientRect().top;
    const el = Array.from(pane.querySelectorAll<HTMLElement>("[data-book-block]"))
      .find(node => node.getBoundingClientRect().bottom > top + 1);
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const current = {block: el.dataset.bookBlock!, offset: Math.max(0, (top - rect.top) / rect.height)};
    position.current = current;
    if (prefs.resume) localStorage.setItem(key, JSON.stringify(current));
    const extent = pane.scrollHeight - pane.clientHeight;
    const fraction = pane.scrollTop >= extent - 1 ? 1 : pane.scrollTop / extent;
    const read = comic ? (section + 1) / index.length : (start + (end - start) * fraction) / blocks.length;
    setProgress(read >= 1 ? 100 : Math.min(99, Math.round(100 * read)));
  }

  // Anchor by paragraph and fractional offset, not pixels from the top of the book.
  useLayoutEffect(() => {
    const pane = view.current!;
    if (prefs.resume) localStorage.setItem("doc:" + pid, doc.id);
    function restore() {
      const p = position.current;
      const el = Array.from(pane.querySelectorAll<HTMLElement>("[data-book-block]"))
        .find(node => node.dataset.bookBlock === p?.block);
      if (el && p && (p.block !== blocks[start].id || p.offset)) {
        const rect = el.getBoundingClientRect();
        pane.scrollTop += rect.top - pane.getBoundingClientRect().top + rect.height * p.offset;
      } else pane.scrollTop = 0;
      track();
    }
    restore();
    pane.scrollLeft = (pane.scrollWidth - pane.clientWidth) / 2;
    const observer = new ResizeObserver(restore);
    observer.observe(pane.firstElementChild!);
    return () => observer.disconnect();
  }, [start, size, scale, prefs.resume]);

  function go(n: number) {
    if (n < 0 || n >= index.length || n === section) return;
    position.current = undefined;
    setSection(n);
    view.current?.focus({preventScroll: true});
  }
  useEffect(() => {
    function keydown(e: KeyboardEvent) {
      if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.defaultPrevented ||
          document.querySelector("dialog[open]") || (e.target as Element).closest("select, input, textarea, [contenteditable]")) return;
      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
      e.preventDefault();
      go(section + (e.key === "ArrowRight" ? 1 : -1));
    }
    window.addEventListener("keydown", keydown);
    return () => window.removeEventListener("keydown", keydown);
  }, [section, index]);
  function font(n: number) {
    setSize(n);
    localStorage.setItem("book-size", String(n));
  }
  function render(b: BookBlock) {
    if (b.img) {
      const src = `/api/docs/${doc.id}/image/${encodeURIComponent(b.img)}`;
      const img = <img src={src} alt={b.en || b.label} width={b.width} height={b.height}
        loading={comic ? "eager" : "lazy"} />;
      return comic ? <figure key={b.id} data-book-block={b.id} style={{width: `${scale}%`, height: `calc(${scale}cqh - var(--caption, 0px))`}}>
        {img}
      </figure> : <button className="bookIllustration" key={b.id} data-book-block={b.id}
        title="放大插图" onClick={() => enlarge(src)}>{img}</button>;
    }
    return b.kind === "heading" ? <h2 key={b.id} data-book-block={b.id}>{b.en || b.label}</h2>
      : <p key={b.id} data-book-block={b.id}>{b.en}</p>;
  }
  return <div className="app bookReader" data-mode={comic ? "comic" : "text"}>
    <header className="appbar row">
      <a className="button" title="返回文献库" aria-label="返回文献库" href="#/library">
        <ArrowLeft /><span className="notphone">文献库</span>
      </a>
      <h1 className="grow truncate running" title={title}>{title}</h1>
      {comic ? <div className="row bookScale">
        <button title="缩小图片" disabled={scale <= 50} onClick={() => zoom(scale - 25)}><Minus /></button>
        <button title="适应窗口" onClick={() => zoom(100)}>{scale === 100 ? "适页" : `${scale}%`}</button>
        <button title="放大图片" disabled={scale >= 400} onClick={() => zoom(scale + 25)}><Plus /></button>
      </div> : <div className="row bookScale">
        <button title="缩小字号" disabled={size <= 14} onClick={() => font(size - 1)}><Minus /></button>
        <output aria-label="字号">{size}</output>
        <button title="放大字号" disabled={size >= 32} onClick={() => font(size + 1)}><Plus /></button>
      </div>}
      <button className="link" title="标准阅读器 · 批注、AI 和附件" aria-label="标准阅读器"
        onClick={() => regular(position.current?.block || blocks[start].id)}>
        <PanelsTopLeft /><span className="notphone">标准阅读器</span>
      </button>
      <button title="设置" onClick={() => pop({kind: "preferences"})}><Settings /></button>
    </header>
    <main ref={view} className="bookView scroll" tabIndex={0} onScroll={track} aria-label={title}>
      <article className={comic ? "bookComic" : "bookText"} style={{fontSize: size}}>
        {blocks.slice(start, end).map(render)}
      </article>
    </main>
    <footer className="bookFoot">
      <progress max="100" value={progress} aria-label="阅读进度" />
      <nav className="row" aria-label="阅读导航">
        <button title={comic ? "上一页" : "上一节"} disabled={!section} onClick={() => go(section - 1)}><ChevronLeft /></button>
        <label className="row grow bookIndex">
          <List /><span className="truncate">{index[section].title}</span>
          <select aria-label={comic ? "跳转页码" : "章节目录"} value={section} onChange={e => go(Number(e.target.value))}>
            {index.map((s, i) => <option key={s.start} value={i}>{s.title}</option>)}
          </select>
        </label>
        <span>{section + 1} / {index.length}</span><span className="bookPercent">{progress}%</span>
        <button title={comic ? "下一页" : "下一节"} disabled={section === index.length - 1} onClick={() => go(section + 1)}><ChevronRight /></button>
      </nav>
    </footer>
    {image && <FigureViewer src={image} close={() => enlarge("")} />}
  </div>;
}
