import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { ArrowLeft, Bookmark, BookmarkCheck, ChevronLeft, ChevronRight, Columns2, List, Minus, NotebookPen, Plus, Search, Settings, Trash2, Type, X } from "lucide-react";
import { bookFile, Modal, useDesk, type Block, type Doc, type Mark } from "./core";
import { editionName } from "./Editions";
import { BookCover } from "./BookShelf";
import { LibraryChatButton } from "./LibraryAI";
import { Text, selection } from "./Text";
import { useMarkHistory } from "./useMarkHistory";
import { chapterOf, useBookPages } from "./useBookPages";
import { projectMark, scripts, useBookScript } from "./useBookScript";
import BookTypography, { fontFamily, loadTypography, type Typography } from "./BookTypography";
import FigureViewer from "./FigureViewer";
import "./book-reader.css";

const bookLimit = 150;
type BookBlock = Block & { width?: number; height?: number };

export function isBook(doc?: Doc) {
  return !!doc?.blocks.length && bookFile(doc.filename);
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

type Props = {
  pid: string;
  title: string;
  doc: Doc;
  docs: Doc[];
  anchor: string;
  switchSource: (id: string) => void;
  updateDoc: (id: string, change: (d: Doc) => Doc) => void;
};

const panelNames = { chapters: "目录", notes: "笔记与书签", modes: "阅读方式", type: "字体与排版", find: "书内搜索" };
type Panel = keyof typeof panelNames;
const modes = { auto:"自动", single:"单栏", spread:"双页", scroll:"滚动" };
const comics = { fit:"适页", width:"适宽", spread:"双页" };
const widths = { auto:"自动宽度", compact:"紧凑", normal:"舒适", wide:"宽版", fit:"适应宽度" };
const widthKey = "book-page-width";

export default function BookReader({ pid, title, doc, docs, anchor, switchSource, updateDoc }: Props) {
  const { pop, prefs, toast, papers } = useDesk();
  const authors = papers.find(p => p.id === pid)?.authors || "";
  const { blocks, notes } = doc;
  const comic = useMemo(() => isComic(doc), [blocks, doc.filename]);
  const { script, choose: chooseScript, convert, display, failed, loading } = useBookScript(doc.id,comic);
  const originalIndex = useMemo(() => sections(blocks, comic), [blocks, comic]);
  const index = useMemo(() => originalIndex.map(s=>({...s,title:convert(s.title)})), [originalIndex,convert]);
  const choices = comic ? comics : modes;
  const key = comic ? "comic-mode" : "book-mode";
  const [layout, setLayout] = useState(() => {
    const saved = localStorage.getItem(key);
    return saved && Object.hasOwn(choices, saved) ? saved : comic ? "fit" : "auto";
  });
  const [type, setType] = useState(() => loadTypography(prefs.size));
  const [width, setWidth] = useState(() => {
    const saved=localStorage.getItem(widthKey);
    return saved && Object.hasOwn(widths,saved) ? saved : "auto";
  });
  const [scale, zoom] = useState(100);
  const [image, enlarge] = useState("");
  const [panel, show] = useState<Panel>();
  const [search, query] = useState("");
  const [reverse, setReverse] = useState(false);
  const [highlight, highlightTerm] = useState("");
  const matches = useMemo(()=>{
    const term=convert(search.trim()).toLowerCase();
    if (panel!=="find" || !term) return [];
    return blocks.filter(b=>display(b).toLowerCase().includes(term) || convert(b.zh).toLowerCase().includes(term));
  },[search, panel, blocks, convert, display]);
  const chapters = useMemo(() => {
    const term = convert(search.trim()).toLowerCase();
    const matches = index.map((s,i)=>({...s,i})).filter(s=>s.title.toLowerCase().includes(term));
    return reverse ? matches.reverse() : matches;
  }, [index,reverse,search,convert]);
  const [selected, select] = useState<ReturnType<typeof selection>>();
  const [draft, edit] = useState<Mark>();
  const touch = useRef<{x:number; y:number} | undefined>(undefined);
  const {view,position,track,restore,section,columns,paged,page,pages,progress,start,end,step,go,jump,turn} = useBookPages({
    pid, did:doc.id, blocks, index, comic, layout, anchor, resumeEnabled:prefs.resume, typography:type, zoom:scale,
  });
  const current = index[section];
  const mark = position.current || {block:blocks[start].id, offset:0};
  function hereBookmark() {
    const p = position.current || mark;
    return notes.find(n => n.bookmark && n.block === p.block && Math.abs((n.bookOffset || 0) - p.offset) < .001);
  }
  const existing = hereBookmark();
  const [, refreshBookmark] = useState(0);
  function trackPage() {
    track();
    // A short scroll can leave the integer progress unchanged. Refresh the
    // control when entering or leaving a bookmark, not on every pixel.
    if (!paged && !comic && hereBookmark() !== existing) refreshBookmark(n=>n+1);
  }
  const history = useMarkHistory(doc, updateDoc, msg => {
    toast(msg); select(undefined); edit(undefined); window.getSelection()?.removeAllRanges();
  }, toast);
  const byBlock = useMemo(() => {
    const result = new Map<string, Mark[]>();
    for (const m of notes) if (m.side === "en" && m.quote && m.end > m.start) {
      const group = result.get(m.block) || [];
      group.push(m); result.set(m.block,group);
    }
    return result;
  }, [notes]);
  function selectText() {
    const found = selection();
    if (!found || script === "original") return select(found);
    const block = blocks.slice(start,end).find(b=>b.id===found.mark.block);
    const mark = block && projectMark(found.mark,display(block),block.en);
    select(mark ? {...found,mark} : undefined);
  }
  function editOriginal(mark: Mark) {
    edit(notes.find(n=>n.id===mark.id));
  }
  function change(patch: Partial<Typography>) {
    setType(old=>({...old,...patch}));
  }
  useEffect(()=>{
    localStorage.setItem("book-type",JSON.stringify(type));
    localStorage.setItem("book-size",String(type.size));
  },[type]);
  // React wheel listeners are passive. Cancel the browser's zoom only over
  // this reader, never in a settings dialog, figure viewer or another tab.
  const reader = useRef<HTMLDivElement>(null);
  useEffect(()=>{
    const el = reader.current!;
    function resize(e: WheelEvent) {
      if (!(e.ctrlKey || e.metaKey) || !e.deltaY || document.querySelector("dialog[open]")) return;
      e.preventDefault();
      const step = e.deltaY < 0 ? 1 : -1;
      if (comic) zoom(n=>Math.min(400,Math.max(50,n+25*step)));
      else setType(old=>({...old,size:Math.min(42,Math.max(12,old.size+step))}));
    }
    el.addEventListener("wheel",resize,{passive:false});
    return ()=>el.removeEventListener("wheel",resize);
  },[comic]);
  function blank(): Mark {
    const p = position.current || mark;
    return {block:p.block, bookOffset:p.offset, quote:"", start:0, end:0, side:"en", color:"gold", text:""};
  }
  function bookmark() {
    const current = hereBookmark();
    if (current) void history.apply(doc.id,{current},"已移除书签");
    else void history.apply(doc.id,{restore:{...blank(),bookmark:true,text:originalIndex[section].title}},"已添加书签");
  }
  function toggle(name: Panel) {
    query(""); select(undefined); show(panel === name ? undefined : name);
  }
  function choose(mode:string) {
    setLayout(mode); localStorage.setItem(key,mode); zoom(100); show(undefined);
  }
  function back() {
    const scope = sessionStorage.getItem("pixnix-scope");
    if (!scope?.startsWith("books:")) sessionStorage.setItem("pixnix-scope", "电子书");
  }
  useEffect(() => {
    function keydown(e: KeyboardEvent) {
      if (e.defaultPrevented || document.querySelector("dialog[open]")) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase()==="f") {
        e.preventDefault(); query(""); show("find"); return;
      }
      if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
      if (e.key === "Escape") { show(undefined); select(undefined); highlightTerm(""); return; }
      if (panel || (e.target as Element).closest("select, input, textarea, [contenteditable]")) return;
      if (["ArrowRight","ArrowLeft","PageDown","PageUp"].includes(e.key)) {
        e.preventDefault(); select(undefined);
        turn(e.key === "ArrowRight" || e.key === "PageDown" ? 1 : -1);
      }
    }
    window.addEventListener("keydown", keydown);
    return () => window.removeEventListener("keydown", keydown);
  });
  const wheel = useRef(0);
  function render(b: BookBlock) {
    if (b.img) {
      const src = `/api/docs/${doc.id}/image/${encodeURIComponent(b.img)}`;
      const img = <img src={src} alt={b.en || b.label} width={b.width} height={b.height}
        loading={comic ? "eager" : "lazy"} onLoad={() => { if (paged) restore(); }} />;
      return comic ? <figure key={b.id} data-book-block={b.id}>{img}</figure> :
        <button className="bookIllustration" key={b.id} data-book-block={b.id}
          title="放大插图" onClick={() => enlarge(src)}>{img}</button>;
    }
    const Tag = b.kind === "heading" ? "h2" : "p";
    const value = display(b);
    const saved = byBlock.get(b.id);
    const marks = value === b.en ? saved : saved?.flatMap(n=>projectMark(n,b.en,value) ?? []);
    return <Tag key={b.id} data-book-block={b.id} data-id={b.id} data-side="en">
      <Text value={value} marks={marks} edit={editOriginal} q={highlight}/>
    </Tag>;
  }
  function tool(name:Panel, Icon:typeof List) {
    return <button title={panelNames[name]} aria-label={panelNames[name]} aria-expanded={panel===name} onClick={()=>toggle(name)}><Icon/></button>;
  }
  return <div className="app bookReader" ref={reader} data-mode={comic ? "comic" : "text"}>
    <header className="row bookHead">
      <a className="button" title="返回文献库" aria-label="返回文献库" href="#/library" onClick={back}>
        <ArrowLeft/><span className="notphone">书架</span>
      </a>
      <h1 className="grow truncate" title={title}>{convert(title)}</h1>
      {comic ? <div className="row bookScale">
        <button title="缩小图片" disabled={scale <= 50} onClick={() => zoom(scale - 25)}><Minus /></button>
        <button title="适应窗口" onClick={() => choose("fit")}>{scale === 100 ? comics[layout as keyof typeof comics] : `${scale}%`}</button>
        <button title="放大图片" disabled={scale >= 400} onClick={() => zoom(scale + 25)}><Plus /></button>
      </div> : <div className="row bookScale notphone">
        <button title="缩小字号" disabled={type.size <= 12} onClick={() => change({size:type.size-1})}><Minus /></button>
        <output aria-label="字号">{type.size}</output>
        <button title="放大字号" disabled={type.size >= 42} onClick={() => change({size:type.size+1})}><Plus /></button>
      </div>}
      <LibraryChatButton/>
      <button title="设置" onClick={() => pop({kind: "preferences"})}><Settings /></button>
    </header>
    <div className="bookStage" data-layout={layout} data-width={comic ? "fit" : width}
      style={{"--inset": `${type.margin}%`, "--paragraph":`${type.spacing}em`} as CSSProperties}>
      {!comic && <small className="chapterHint truncate">{current.title}</small>}
      <main ref={view} className={"bookView scroll" + (paged ? " paged" : "")} data-columns={columns} tabIndex={0}
        onScroll={trackPage} aria-label={title} onPointerDown={()=>select(undefined)}
        onMouseUp={selectText} onKeyUp={e=>{ if (e.shiftKey) selectText(); }}
        onTouchStart={e=>{const t=e.touches[0]; touch.current=e.touches.length===1 ? {x:t.clientX,y:t.clientY} : undefined;}}
        onTouchEnd={e=>{
          const t=touch.current, end=e.changedTouches[0]; touch.current=undefined;
          if (!window.getSelection()?.isCollapsed) {selectText();return;}
          if (!t || !end || scale!==100 || (!paged && !comic)) return;
          const dx=end.clientX-t.x;
          if (Math.abs(dx)>55 && Math.abs(dx)>2*Math.abs(end.clientY-t.y)) turn(dx<0 ? 1 : -1);
        }}
        onWheel={e=>{
          if (!paged || e.ctrlKey || e.metaKey || Math.abs(e.deltaY)<5 || performance.now()-wheel.current<350) return;
          wheel.current=performance.now(); turn(e.deltaY>0 ? 1 : -1);
        }}>
        {comic ? <article className="bookComic" style={{width:`${scale}%`, "--scale":scale/100} as CSSProperties}>
          {index.slice(section,section+step).map((s,i)=><div key={s.start}>
            {blocks.slice(s.start,index[section+i+1]?.start).map(render)}
          </div>)}
        </article> : <article className="bookText" lang={script==="simplified" ? "zh-Hans" : script==="traditional" ? "zh-Hant" : undefined}
          style={{fontSize:type.size, fontFamily:fontFamily(type.font), lineHeight:type.leading}}>
          {blocks.slice(start,end).map(render)}
        </article>}
      </main>
    </div>
    <nav className="bookRail" aria-label="阅读工具">
      {tool("chapters",List)}{tool("notes",NotebookPen)}{tool("modes",Columns2)}{!comic && tool("type",Type)}
      {!comic && tool("find",Search)}
      <button title={existing ? "移除书签" : "添加书签"} aria-pressed={!!existing} disabled={history.pending} onClick={bookmark}>
        {existing ? <BookmarkCheck/> : <Bookmark/>}
      </button>
    </nav>
    <footer className="bookFoot">
      <nav className="row" aria-label="阅读导航">
        <button className="border" title="上一页" disabled={!section && !page && (comic || paged)} onClick={()=>turn(-1)}><ChevronLeft/><span className="notphone">上一页</span></button>
        {!comic && <button title="上一节" className="notphone" disabled={!section} onClick={()=>go(section-1)}>上一节</button>}
        <label className="row grow bookIndex">
          <span className="truncate">{current.title}</span>
          <select aria-label={comic ? "跳转页码" : "章节目录"} value={section} onChange={e => go(Number(e.target.value))}>
            {index.map((s, i) => <option key={s.start} value={i}>{s.title}</option>)}
          </select>
        </label>
        <span>{comic ? `${section+1}${step>1 && section+1<index.length ? `–${section+2}` : ""} / ${index.length}` :
          paged ? `${page+1} / ${pages}` : `${section+1} / ${index.length}`}</span><span className="bookPercent">{progress}%</span>
        {!comic && <button title="下一节" className="notphone" disabled={section===index.length-1} onClick={()=>go(section+1)}>下一节</button>}
        <button className="border" title="下一页" disabled={section+step>=index.length && page+1>=pages && (comic || paged)} onClick={()=>turn(1)}><span className="notphone">下一页</span><ChevronRight/></button>
      </nav>
      <progress max="100" value={progress} aria-label="阅读进度" />
    </footer>
    {panel && <>
      <div className="bookDismiss" onClick={()=>show(undefined)} />
      <aside className="bookPanel scroll" aria-label={panelNames[panel]}>
        <div className="row space"><h3>{panelNames[panel]}</h3><button aria-label="关闭面板" onClick={()=>show(undefined)}><X/></button></div>
        {panel === "type" && <>
          <h4>简繁转换</h4>
          <div className="bookChoices bookScripts" role="group" aria-label="简繁转换" aria-busy={loading}>
            {(Object.keys(scripts) as (keyof typeof scripts)[]).map(key=>
              <button key={key} aria-pressed={script===key} onClick={()=>{
                window.getSelection()?.removeAllRanges(); highlightTerm(""); chooseScript(key);
              }}>{scripts[key]}</button>)}
          </div>
          {failed ? <p role="alert" className="error">本地词典未能加载，请切回原文后重试。</p> :
            <small>{loading ? "正在加载本地词典…" : "仅对本书生效，不修改原文件。"}</small>}
          <BookTypography value={type} change={change}/>
        </>}
        {panel === "modes" && <>
          <h4>{comic ? "画面适配" : "页面模式"}</h4>
          <div className="bookChoices">{Object.entries(choices).map(([key,label])=>
            <button key={key} aria-pressed={layout===key} onClick={()=>choose(key)}>{label}</button>)}</div>
          {!comic && <>
            <h4>正文宽度</h4>
            <div className="bookChoices bookWidths">{Object.entries(widths).map(([key,label])=>
              <button key={key} aria-pressed={width===key} onClick={()=>{
                setWidth(key);localStorage.setItem(widthKey,key);show(undefined);
              }}>{label}</button>)}</div>
          </>}
          <p className="note">{comic ? "适页显示整张图，适宽可上下滚动。窄屏自动改为单页。Ctrl + 滚轮缩放图片。" : "自动模式随宽度切换单双栏。适应宽度会用满可读区域，保留左右留白。Ctrl + 滚轮调字号。"}</p>
        </>}
        {panel === "find" && <>
          <input type="search" placeholder="搜索全书" autoFocus value={search} onChange={e=>query(e.target.value)}/>
          {search.trim() && <small>匹配 {matches.length} 段{matches.length>100 ? "，显示前 100 段" : ""}</small>}
          <div className="chapterList">{matches.slice(0,100).map(b=>{
            const term=convert(search.trim()).toLowerCase();
            const text=display(b).toLowerCase().includes(term)?display(b):convert(b.zh);
            const at=text.toLowerCase().indexOf(term);
            return <button key={b.id} onClick={()=>{highlightTerm(term);jump(b.id);show(undefined);}}>
              {text.slice(Math.max(0,at-24),at+term.length+50)}
            </button>;
          })}</div>
        </>}
        {panel === "chapters" && <>
          <div className="row bookSummary">
            <BookCover did={doc.id} title={title} authors={authors}/>
            <div className="grow"><h3>{convert(title)}</h3><small>{authors}</small></div>
            <button className="border" title={reverse ? "正序排列" : "倒序排列"} onClick={()=>setReverse(!reverse)}>{reverse ? "正序" : "倒序"}</button>
          </div>
          {docs.length>1 && <select className="bookAttachment" aria-label="切换附件版本" value={doc.id} onChange={e=>switchSource(e.target.value)}>
            {docs.map(d=><option key={d.id} value={d.id}>{editionName(d)}</option>)}
          </select>}
          <input autoFocus type="search" placeholder={comic?"搜索页码":"搜索章节"} value={search} onChange={e=>query(e.target.value)}/>
          <div className="chapterList">{chapters.map(s =>
            <button key={s.start} aria-current={s.i===section ? "location" : undefined} className={s.i===section ? "active" : ""}
              onClick={()=>{go(s.i); show(undefined);}}>{s.title}</button>)}</div>
          {!chapters.length && <p className="note">没有找到匹配项</p>}
        </>}
        {panel === "notes" && <>
          <div className="row bookSummary"><div className="grow"><h3>{convert(title)}</h3><small>已读 {progress}% · {notes.length} 条记录</small></div><BookCover did={doc.id} title={title} authors={authors}/></div>
          <button className="border" onClick={()=>edit(blank())}><Plus/>写想法</button>
          {!notes.length && <p className="note">选中文字可以划线、写想法。点书签图标记住这一页。</p>}
          {notes.map(n => <div className="row bookNote" key={n.id}>
            <button className="grow" onClick={()=>{jump(n.block,n.bookOffset);show(undefined);}}>
              <small>{n.bookmark ? "书签" : index[chapterOf(index,blocks.findIndex(b=>b.id===n.block))].title}</small>
              {n.quote && <span>{n.quote}</span>}{n.text && <b>{n.bookmark ? convert(n.text) : n.text}</b>}
            </button>
            {!n.bookmark && <button title="编辑笔记" onClick={()=>edit(n)}><NotebookPen/></button>}
            <button title="删除记录" disabled={history.pending} onClick={()=>{
              if (n.bookmark || confirm("删除这条记录及其划线？")) void history.apply(doc.id,{current:n},"记录已删除");
            }}><Trash2/></button>
          </div>)}
        </>}
      </aside>
    </>}
    {selected && !draft && <div className="row bookSelection" style={{left:Math.max(104,Math.min(innerWidth-104,selected.x)), top:Math.min(innerHeight-60,selected.y)}} onMouseDown={e=>e.preventDefault()}>
      <button disabled={history.pending} onClick={()=>void history.apply(doc.id,{restore:selected.mark},"已划线 · Ctrl+Z 撤销")}>划线</button>
      <button onClick={()=>edit(selected.mark)}>写想法</button>
      <button aria-label="关闭" onClick={()=>select(undefined)}><X/></button>
    </div>}
    {draft && <Modal title="阅读笔记" close={()=>edit(undefined)}>
      <div className="stack">
        {draft.quote && <p className="info">{draft.quote}</p>}
        <textarea autoFocus value={draft.text} maxLength={20000} rows={4} placeholder="写下你的想法…" onChange={e=>edit({...draft,text:e.target.value})}/>
        <div className="row end wrap">
          {draft.id && draft.end>draft.start && <button disabled={history.pending} onClick={()=>void history.apply(doc.id,{
            current:notes.find(n=>n.id===draft.id), restore:draft.text.trim()?{...draft,start:0,end:0}:undefined},"已取消划线")}>取消划线</button>}
          <button className="primary" disabled={history.pending || (!draft.quote && !draft.text.trim())} onClick={()=>void history.apply(doc.id,{
            current:notes.find(n=>n.id===draft.id),restore:draft},"笔记已保存")}>保存笔记</button>
        </div>
      </div>
    </Modal>}
    {image && <FigureViewer src={image} close={() => enlarge("")} />}
  </div>;
}
