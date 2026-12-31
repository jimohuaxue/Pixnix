import {
  Fragment,
  useState,
  useRef,
  useEffect,
  useLayoutEffect,
  useMemo,
  type Dispatch,
  type SetStateAction,
  type CSSProperties,
  type ReactNode,
} from "react";
import {
  LibraryBig,
  ChevronRight,
  ChevronLeft,
  ChevronDown,
  ChevronUp,
  Settings,
  NotebookPen,
  Star,
  Search,
  ScanLine,
  Quote,
  PanelLeft,
  Files,
  FileText,
  FilePlus2,
  Languages,
  Volume2,
  Highlighter,
  Undo2,
  Redo2,
  MessageSquarePlus,
  Sparkles,
  Copy,
  X,
  Minus,
  Plus,
  Trash2,
  Download,
  BookOpen,
  Columns2,
  Rows2,
  LoaderCircle,
  Maximize2,
  MoreHorizontal,
  BookMarked,
  PenLine,
  ArrowUpRight,
  ArrowLeft,
  Check,
  PanelRight,
  Scan,
} from "lucide-react";
import {
  useDesk,
  api,
  modelHint,
  modelTarget,
  request,
  fail,
  Logo,
  Modal,
  save,
  pretty,
  type Paper,
  type Mark,
  type Block,
  type Doc,
  type Chat,
} from "./core";
import ChatBox from "./Chat";
import BookReader, { bookLimit, isBook, type BookBlock } from "./BookReader";
import { PaperSelector } from "./Appearance";
import PdfChat from "./PdfChat";
import PdfPages, { pdfChoice, type Bookmarks, type Clip, type Destination } from "./PdfPages";
import PdfDrawer from "./PdfDrawer";
import FigureViewer from "./FigureViewer";
import Split from "./Split";
import { JobButton, useJobs } from "./Jobs";
import { useReflow, placeMath, EquationTools, figureLabels } from "./Reflow";
import { PageMath, useFormulas, useReview, Vision } from "./Vision";
import { Text, selection } from "./Text";
import { PaperTable, splitTable } from "./PaperTable";
import type { SearchHit } from "./FullSearch";
import { editionName } from "./Editions";
import { highlighted, useMarkHistory } from "./useMarkHistory";
import "./reader.css";

const layouts = ["双栏", "上下", "原文", "中文"] as const;
type Layout = (typeof layouts)[number];
const emptyNote = (id: string): Mark => ({
  block: id,
  quote: "",
  side: "en",
  start: 0,
  end: 0,
  text: "",
  color: "gold",
});
const screen = () => window.innerWidth > 950;
function startPage(doc:Doc | undefined, resume:boolean) {
  if (!doc?.pages || !doc.filename.toLowerCase().endsWith('.pdf') || doc.part==='revision') return 0;
  if (resume && localStorage.getItem('pdf-mode:'+doc.id)==='text') return 0;
  const n = resume ? Number(localStorage.getItem('pdf-page:'+doc.id)) : 1;
  return Number.isInteger(n) && n>=1 && n<=doc.pages ? n : 1;
}
function asset(d: Doc, b: Block) {
  if (b.crop) return `/api/docs/${d.id}/crop/${b.crop}`;
  return (
    `/api/docs/${d.id}/` +
    (b.img ? "image/" + encodeURIComponent(b.img) : "page/" + b.page)
  );
}
function name(d?: Doc) {
  if (d && (d.label || d.part === "version")) return editionName(d);
  if (d?.part === "revision") return "校订版";
  return d?.part === "supp"
    ? "Supplement"
    : d?.part === "abstract"
      ? "摘要"
      : "正文";
}
const visibleTitle = (b?: Block) => b?.nav || b?.zh || b?.en || "";
function shorten(b: Block) {
  const label = visibleTitle(b),
    m = label.match(/^(\d+(?:\.\d+)*|S\d+)[.、\s]+(.*)/);
  return m ? [m[1], m[2]] : ["", label];
}
function toc(d: Doc) {
  const hs = d.blocks.filter((x) => x.kind === "heading");
  return hs.length
    ? hs
    : d.blocks
        .filter((b, i) => !i || (b.page && d.blocks[i - 1]?.page !== b.page))
        .map((b) => ({
          ...b,
          nav: b.page ? `第 ${b.page} 页` : b.label || "文摘",
        }));
}

export default function Reader({
  paper,
  change,
  target,
}: {
  target?: SearchHit;
  paper: Paper;
  change: Dispatch<SetStateAction<Paper | null>>;
}) {
  const { toast, pop, edit, cfg, prefs, read } = useDesk();
  const revision = paper.docs.find(d => d.part === "revision");
  const [did, setDid] = useState(() => {
    const requested = location.hash.split("/")[3];
    const last = prefs.resume && localStorage.getItem("doc:" + paper.id);
    if (requested) return requested;
    return last && last !== revision?.id ? last : "";
  }),
    source = paper.docs.find((d) => d.id === did) || paper.docs[0];
  const [focus, setFocus] = useState(() => !target && isBook(source));
  const [bookAnchor, setBookAnchor] = useState("");
  const focused = focus && isBook(source);
  // An explicit search destination wins over the last saved page and layout.
  const [entry] = useState(() => {
    if (!target || source?.id !== target.doc) return;
    const block = source.blocks.find(b => b.id === target.block);
    if (target.page && target.page > 0 && target.page <= source.pages && startPage(source, false)) {
      const snippet = target.kind === "original" ? target.snippet.replace(/^…|…$/g, "") : block?.en.slice(0, 64);
      return { page: target.page, snippet, region: target.region, offset: target.offset, block: "" };
    }
    if (block) return { page: 0, block: block.id };
  });
  const [page, setPage] = useState(() => entry?.page ?? startPage(source,prefs.resume));
  const [dest, destination] = useState<Destination | undefined>(() => entry?.page ? entry : undefined);
  const [outline, setOutline] = useState<Bookmarks>();
  const [pdfZoom, scalePdf] = useState(100), [drawing, draw] = useState(false);
  const [clip, setClip] = useState<Clip>();
  const [companion, openChat] = useState(screen);
  const flow = useReflow(source, !page);
  const doc = flow.doc!;
  // Only window the standard reader for books. Search, chat and notes still use
  // all source blocks, including those outside the current group.
  const [bookTarget, setBookTarget] = useState(entry?.block || "");
  const book = isBook(doc);
  const bookStart = useMemo(() => {
    if (!book || !bookTarget) return 0;
    const index = doc.blocks.findIndex(b => b.id === bookTarget);
    return Math.floor(Math.max(0, index) / bookLimit) * bookLimit;
  }, [book, doc?.blocks, bookTarget]);
  const visible = book ? doc.blocks.slice(bookStart, bookStart + bookLimit) : doc?.blocks;
  const [layout, setLayout] = useState<Layout>(
      (localStorage.getItem("layout") as Layout) || prefs.layout,
    ),
    [size, zoom] = useState(Number(localStorage.getItem("size")) || prefs.size),
    [side, toggleSide] = useState(screen),
    [tab, selectTab] = useState("目录"),
    [active, activate] = useState(""),
    [progress, percent] = useState(0),
    [popup, show] = useState(""),
    [image, enlarge] = useState(""),
    [draft, note] = useState<Mark | null>(null),
    [chosen, choose] = useState<ReturnType<typeof pdfChoice>>(),
    [quote, setQuote] = useState<Mark | null>(null),
    [def, meaning] = useState(""),
    [ipa, phonetic] = useState(""),
    [provider, setProvider] = useState(""),
    [translating, busy] = useState(""),
    [q, query] = useState(""),
    [match, hit] = useState(0),
    [previewDoc, preview] = useState(() =>
      prefs.resume && doc && localStorage.getItem("pdf-open:" + doc.id) === "1" ? doc.id : "",
    ),
    [vision, setVision] = useState(false),
    [back, previous] = useState("");
  useEffect(() => {
    setLayout(entry?.block ? "双栏" : (localStorage.getItem("layout") as Layout) || prefs.layout);
    zoom(Number(localStorage.getItem("size")) || prefs.size);
  }, [prefs]);
  const view = useRef<HTMLDivElement>(null),
    find = useRef<HTMLInputElement>(null),
    initial = useRef(entry?.block || ""),
    audio = useRef<HTMLAudioElement | null>(null),
    alive = useRef(true),
    lookup = useRef(0);
  const ds = paper.docs,
    main = ds.find((d) => d.part === "main"),
    supp = ds.find((d) => d.part === "supp");
  const bookmarks = page && outline?.id === doc?.id && outline?.items.length ? outline.items : undefined;
  const sections = useMemo(() => bookmarks || (doc ? toc(doc) : []), [bookmarks,doc?.blocks]),
    tables = useMemo(
      () => new Map(doc?.blocks.map((b) => [b.id, splitTable(b)])),
      [doc?.blocks],
    ),
    figs =
      doc?.blocks.filter(
        (b) => b.img || b.kind === "figure" || tables.get(b.id),
      ) || [],
    refs = useMemo(
      () => doc?.blocks.filter((b) => b.kind === "reference") || [],
      [doc?.blocks],
    );
  const matches = useMemo(
    () =>
      !q.trim()
        ? []
        : doc?.blocks.filter((b) =>
            (b.en + " " + b.zh).toLowerCase().includes(q.trim().toLowerCase()),
          ) || [],
    [doc, q],
  );
  const notes = ds.flatMap((d) =>
    d.notes.map((n) => ({
      ...n,
      did: d.id,
      part: name(d),
      label: n.pdfPage ? `第 ${n.pdfPage} 页` : d.blocks.find((b) => b.id === n.block)?.label || n.block,
    })),
  );
  const pdf = doc?.filename.toLowerCase().endsWith(".pdf"),
    direct = !!page && !vision,
    comparing = !!pdf && !page && previewDoc === doc.id,
    number = Math.max(1, Math.min(24, size)),
    isSingle = layout === "原文" || layout === "中文";
  const queue = useJobs(doc?.id);
  const batch = queue.active.find(j => j.doc === doc?.id && j.kind === "translate");
  const scanning = queue.active.find(j => j.doc === doc?.id && j.kind === "scan");
  const translation = queue.current("translate");
  const scan = queue.current("scan");
  const typeset = queue.current("typeset");
  const typesetting = queue.active.find(j => j.doc === doc?.id && j.kind === "typeset");
  const formulas = useFormulas(pdf ? doc?.id : undefined,
    `${scan?.id}:${scan?.done}:${typeset?.id}:${typeset?.done}`);
  useEffect(() => {
    if (typeset?.state === "failed") toast(typeset.error);
  }, [typeset?.id, typeset?.state]);
  useEffect(() => {
    if (!doc || !translation?.done) return;
    let cancelled = false;
    const id = doc.id;
    api<Record<string, {zh:string; model:string}>>(`docs/${id}/translations`)
      .then(rows => {
        if (cancelled) return;
        updateDoc(id, d => ({...d, blocks: d.blocks.map(b =>
          rows[b.id] && !b.zh ? {...b, ...rows[b.id]} : b
        )}));
      }).catch(e => { if (!cancelled) toast(fail(e)) });
    return () => { cancelled = true };
  }, [doc?.id, translation?.id, translation?.done]);
  const review = useReview(doc?.id, page);
  useEffect(()=>{
    if (!doc || !pdf) return;
    if (prefs.resume) {
      localStorage.setItem('doc:'+paper.id,doc.id);
      localStorage.setItem('pdf-mode:'+doc.id,page ? 'pdf':'text');
      if (page) localStorage.setItem('pdf-page:'+doc.id,String(page));
    }
    if (page) activate((sections.find(b=>b.page===page) || sections.filter(b=>b.page && b.page<page).at(-1))?.id || '');
  },[page,doc?.id,prefs.resume,sections]);
  const { byBlock, unplaced, spans, tools, hidden, missing } = useMemo(
    () => placeMath(doc, flow.data, formulas.items), [doc, flow.data, formulas.items],
  );
  const { groups, grouped } = useMemo(
    () => figureLabels(doc, flow.data), [doc, flow.data],
  );
  const pending =
    doc?.blocks.filter(
      (b) => !b.zh && b.en.trim() && !flow.fragments.has(b.id) && !["reference", "page"].includes(b.kind),
    ) || [];
  function updateDoc(id: string, fn: (d: Doc) => Doc) {
    change((p) =>
      p?.id === paper.id
        ? { ...p, docs: p.docs.map((d) => (d.id === id ? fn(d) : d)) }
        : p,
    );
  }
  function updateChats(t?: Chat) {
    change(p=>p?.id===paper.id ? {...p,chats:t ? [...p.chats,t] : []}:p);
  }
  function clearSelection() {
    setQuote(null); setClip(undefined); draw(false);
  }
  function dismiss() {
    choose(undefined);
    meaning("");
    lookup.current++;
    show("");
  }
  function changeLayout(l: Layout) {
    const anchor = here();
    if (page) initial.current = anchor;
    clearSelection(); dismiss(); destination(undefined);
    setLayout(l);
    localStorage.setItem("layout", l);
    setPage(0);
    requestAnimationFrame(() => jump(anchor, false));
  }
  function block(id: string) {
    return document.getElementById("b-" + id);
  }
  function here(includeHeading = false) {
    const v = view.current;
    if (!v || !doc) return "";
    if (page) {
      const paragraph = doc.blocks.find(
        (b) => b.page === page && b.en && b.kind !== "heading",
      );
      return paragraph?.id || active || doc.blocks[0]?.id;
    }
    const top = v.getBoundingClientRect().top + 12;
    const el = Array.from(v.querySelectorAll<HTMLElement>("[data-item]")).find(
      (el) =>
        el.getBoundingClientRect().bottom > top &&
        (includeHeading || !el.matches(".heading")) && !el.closest("details:not([open])"),
    );
    return el?.dataset.item || active || doc.blocks[0]?.id;
  }
  function jump(id: string, flash = true) {
    const v = view.current,
      el = block(id);
    if (book && v) {
      setBookTarget(id);
      if (!el) initial.current = id;
    }
    if (!el || !v) return;
    const details = el.closest("details");
    if (details) details.open = true;
    v.scrollTop +=
      el.getBoundingClientRect().top - v.getBoundingClientRect().top - 20;
    if (flash)
      el.animate(
        [{ backgroundColor: "var(--soft)" }, { backgroundColor: "transparent" }],
        { duration: 950 },
      );
  }
  function focusBook() {
    // Near the end a jump can be clamped by the viewport; keep its target if
    // still visible instead of silently returning to an earlier chapter.
    const rect = block(bookTarget)?.getBoundingClientRect();
    const pane = view.current!.getBoundingClientRect();
    setBookAnchor(rect && rect.bottom > pane.top && rect.top < pane.bottom ? bookTarget : here(true));
    dismiss();
    setFocus(true);
  }
  function move(id: string) {
    const b=doc.blocks.find(b=>b.id===id);
    if (page && b?.page) {
      jumpPdf(doc.id,{page:b.page,snippet:q.trim() || b.en.slice(0,60)});
    } else if (page) {
      initial.current = id;
      setPage(0);
      requestAnimationFrame(() => jump(id));
    } else jump(id);
    if (!screen()) toggleSide(false);
  }
  function goto(id: string, target = "") {
    if (!id) return;
    if (doc?.id === id) {
      if (target) move(target);
      return;
    }
    if (translating) {
      toast("请等待本段翻译完成");
      return;
    }
    const next = ds.find(d => d.id === id);
    const saved = isBook(next) && prefs.resume && localStorage.getItem("book-standard:" + id);
    initial.current = target || saved || "";
    setBookTarget(initial.current);
    preview(prefs.resume && localStorage.getItem("pdf-open:" + id) === "1" ? id : "");
    setDid(id);
    history.replaceState(null, "", `#/read/${paper.id}/${id}`);
    setPage(target ? 0 : startPage(next,prefs.resume));
    setVision(false); destination(undefined); clearSelection(); scalePdf(100);
    selectTab("目录");
    dismiss();
    query("");
    previous("");
    if (!screen()) toggleSide(false);
  }
  function switchDoc(d: Doc | undefined, part: string) {
    if (d) goto(d.id);
    else pop({ kind: "attach", paper, part });
  }
  function scroll() {
    const el = view.current;
    if (!el || !doc || page) return;
    const y = el.getBoundingClientRect().top + 54;
    let id = sections[0]?.id;
    for (const b of sections) {
      const rect = block(b.id)?.getBoundingClientRect();
      if (rect && rect.top <= y) id = b.id;
      else if (rect) break;
    }
    activate(id || "");
    const frac = el.scrollTop / Math.max(1, el.scrollHeight - el.clientHeight);
    const completed = book ? (bookStart + frac * visible.length) / doc.blocks.length : frac;
    percent(Math.min(100, Math.round(completed * 100)));
    if (prefs.resume && !flow.loading) {
      localStorage.setItem("position:" + doc.id, String(el.scrollTop));
      // Pixel offsets are not interchangeable across compact/reflowed layouts.
      if (pdf) localStorage.setItem("pdf-block:" + doc.id, here(true));
      if (book) localStorage.setItem("book-standard:" + doc.id, here(true));
    }
  }
  useLayoutEffect(() => {
    if (!doc || page || flow.loading || focused) return;
    if (prefs.resume) localStorage.setItem("doc:" + paper.id, doc.id);
    const el = view.current!;
    const pos = prefs.resume
      ? localStorage.getItem("position:" + doc.id)
      : null;
    const savedBlock = prefs.resume && pdf && localStorage.getItem("pdf-block:" + doc.id);
    const target =
      initial.current ||
      (savedBlock && block(savedBlock) && savedBlock) ||
      (!pos && sections.some((b) => b.id === "sec-3") ? "sec-3" : "");
    initial.current = "";
    if (target) jump(target, false);
    else el.scrollTop = Number(pos) || 0;
    scroll();
    let cancel = false;
    document.fonts.ready.then(() => {
      if (cancel) return;
      if (target) jump(target, false);
      scroll();
    });
    return () => {
      cancel = true;
    };
  }, [doc?.id, page === 0, flow.loading, focused, bookStart]);
  useEffect(() => {
    const el = document.querySelector(".toc .active") as HTMLElement | null;
    if (el && el.parentElement) {
      const par = el.parentElement;
      const box = el.getBoundingClientRect(),
        r = par.getBoundingClientRect();
      if (box.top < r.top || box.bottom > r.bottom)
        par.scrollTop += box.top - r.top - par.clientHeight / 2;
    }
  }, [active, tab, side]);
  useEffect(() => {
    if (!doc) return;
    const resize = () => toggleSide(screen());
    const key = (e: KeyboardEvent) => {
      if (focused || document.querySelector("dialog[open]")) return;
      if ((e.ctrlKey || e.metaKey) && e.key === "f") {
        e.preventDefault();
        show("find");
        if (page && !doc.blocks.some(b=>b.page)) setPage(0);
        requestAnimationFrame(() => find.current?.focus());
      }
      if (e.key === "Escape") {
        dismiss();
        query("");
        clearSelection(); destination(undefined);
        if (!screen()) toggleSide(false);
      }
    };
    window.addEventListener("keydown", key);
    const media = matchMedia("(max-width:950px)");
    media.addEventListener("change", resize);
    return () => {
      window.removeEventListener("keydown", key);
      media.removeEventListener("change", resize);
    };
  }, [doc?.id,!!page,focused]);
  useEffect(
    () => () => {
      alive.current = false;
      audio.current?.pause();
    },
    [],
  );
  useEffect(() => {
    if (matches[match]) move(matches[match].id);
  }, [q, match]);
  function capture() {
    if (drawing) return;
    const found = direct ? pdfChoice(doc) : selection();
    if (found) {
      meaning("");
      choose(found);
      show("");
      lookup.current++;
    }
  }
  async function translate(b: Block) {
    if (!cfg.configured) return toast(modelHint(cfg));
    if (!confirmTranslation("当前段落")) return false;
    busy(b.id);
    try {
      const t = await api<{ zh: string; model: string }>("translate", {
        ...modelTarget(cfg),
        doc: doc.id,
        block: b.id,
      });
      if (alive.current)
        updateDoc(doc.id, (d) => ({
          ...d,
          blocks: d.blocks.map((x) => (b.id === x.id ? { ...x, ...t } : x)),
        }));
      return true;
    } catch (e) {
      toast(fail(e));
      return false;
    } finally {
      busy("");
    }
  }
  function all() {
    show("");
    if (batch) return queue.show(true);
    if (!pending.length) return toast("可翻译段落已有中文");
    queue.submit(doc.id, "translate", `${name(doc)} · ${pending.length} 个未译段落`);
  }
  function typesetMath(index?: number) {
    show("");
    if (typesetting) return queue.show(true);
    const eq = index === undefined ? null : flow.data?.equations[index];
    const label = eq ? `第 ${eq.page} 页 · 单条公式 ${eq.number}` : `补排 ${missing} 条公式`;
    queue.submit(doc.id, "typeset", label, index);
  }
  function scanAll() {
    show("");
    if (scanning) return queue.show(true);
    queue.submit(doc.id, "scan", `${name(doc)} · 共 ${doc.pages} 页`);
  }
  function confirmTranslation(scope:string) {
    return confirm(`发送至 ${cfg.active} · ${cfg.base}\n将发送${scope}用于翻译，可能产生费用。${cfg.base.startsWith("http:") ? "当前连接为 HTTP 明文。" : ""}\n确认发送？`);
  }
  async function lookupWord() {
    if (!chosen) return;
    if (cfg.configured && !confirmTranslation("选文（短词会附上所在段落的部分原文）")) return;
    const id = ++lookup.current;
    meaning("正在翻译…");
    phonetic("");
    setProvider("");
    const text = chosen.mark.quote;
    if (/^[a-zA-Z][a-zA-Z’' ‑–-]{0,63}$/.test(text)) {
      api<{ ipa: string }>("phonetics", { text })
        .then((r) => {
          if (id === lookup.current) phonetic(r.ipa);
        })
        .catch(() => {}); // The translation remains usable without eSpeak.
    }
    try {
      const r = await api<{ zh: string; model: string }>("translate", {
        ...modelTarget(cfg),
        doc: doc.id,
        block: chosen.mark.block,
        quote: chosen.mark.quote,
      });
      if (id === lookup.current) {
        meaning(r.zh);
        setProvider(r.model);
      }
    } catch (e) {
      if (id === lookup.current) meaning(fail(e));
    }
  }
  async function speak(text: string) {
    try {
      audio.current?.pause();
      const url = URL.createObjectURL(
        await (await request("speak", { text })).blob(),
      );
      const current = (audio.current = new Audio(url));
      current.onended = () => URL.revokeObjectURL(url);
      await current.play();
    } catch (e) {
      toast(fail(e));
    }
  }
  const [markError, setMarkError] = useState("");
  const historyActions = useMarkHistory(focused ? undefined : doc, updateDoc, (message) => {
    note(null);
    setMarkError("");
    dismiss();
    destination(undefined);
    window.getSelection()?.removeAllRanges();
    toast(message);
  }, message => draft ? setMarkError(message) : toast(message));
  const originalMark = draft?.id ? doc?.notes.find(n => n.id === draft.id) : undefined;
  function saveNote(m: Mark, remove = false) {
    if (remove && !confirm("删除整条批注，包括笔记和划线？")) return;
    setMarkError("");
    void historyActions.apply(doc.id, { current: originalMark, restore: remove ? undefined : m },
      remove ? "已删除批注" : m.text.trim() ? "已保存到本地" : "已划线 · Ctrl+Z 撤销");
  }
  function unmark(m: Mark, owner = doc.id) {
    const current = ds.find(d => d.id === owner)?.notes.find(n => n.id === m.id);
    if (!current) return;
    setMarkError("");
    // Keep the quote and page for the notes list, but clear both kinds of visual anchors.
    const restore = m.text.trim() || current.text.trim()
      ? { ...current, text: m.text.trim() ? m.text : current.text, pdfRects: [], start: 0, end: 0 }
      : undefined;
    void historyActions.apply(owner, { current, restore }, restore ? "已取消划线，笔记已保留" : "已取消划线");
  }
  function exportNotes() {
    const out = notes
      .map(
        (n) =>
          `## ${n.part} · ${n.label}\n\n> ${n.quote.replaceAll("\n", "\n> ")}\n\n${n.text}`,
      )
      .join("\n\n");
    save(
      new Blob([
        `# ${paper.title}\n\n${out}\n\n## 对话\n\n` +
          paper.chats
            .map((t) => `### ${t.question}\n\n${t.answer}\n`)
            .join("\n"),
      ]),
      "Pixnix-笔记.md",
    );
  }
  function citeJump(id: string) {
    previous(here());
    move(id);
  }
  function font(delta: number) {
    const s = Math.max(14, Math.min(size + delta, 24));
    zoom(s);
    localStorage.setItem("size", String(s));
  }
  function showFind() {
    if (!doc.blocks.some(b=>b.page)) setPage(0);
    show("find");
    requestAnimationFrame(() => find.current?.focus());
  }
  function pageView(n: number, withVision = false) {
    setPage(n);
    setVision(withVision);
    destination(n ? {page:n} : undefined);
    clearSelection(); previous('');
    dismiss();
    if (withVision && view.current) view.current.scrollTop = 0;
  }
  function jumpPdf(id:string, target:Destination) {
    if (translating && doc.id!==id) return;
    if (id!==doc.id) goto(id);
    setVision(false); setPage(target.page); destination({...target});
    if (!screen()) {openChat(false);toggleSide(false)}
  }
  function pageMath(items: typeof formulas.items) {
    const n = items[0].page;
    return <PageMath key={n} items={items} open={() => pageView(n, true)} />;
  }
  const header = (
    <header className="appbar row">
      <Logo />
      <span className="sep notphone" />
      <a className="button" title="返回文献库" href="#/library">
        <LibraryBig />
        <span className="notphone">文献库</span>
      </a>
      <ChevronRight className="small muted notphone" />
      <span className="grow truncate running" title={paper.title}>
        {paper.title}
      </span>
      {(historyActions.canUndo || historyActions.canRedo) && <div className="markHistory row" role="group" aria-label="划线与批注历史">
        {historyActions.canUndo && <button aria-label="撤销划线" title="撤销划线或批注 · Ctrl+Z" disabled={historyActions.pending}
          onClick={() => historyActions.replay("undo")}><Undo2/></button>}
        {historyActions.canRedo && <button aria-label="重做划线" title="重做划线或批注 · Ctrl+Shift+Z" disabled={historyActions.pending}
          onClick={() => historyActions.replay("redo")}><Redo2/></button>}
      </div>}
      <button
        title={paper.favorite ? "取消星标" : "添加星标"}
        onClick={() =>
          edit(paper, { favorite: !paper.favorite }).catch((e) =>
            toast(fail(e)),
          )
        }
      >
        <Star className={paper.favorite ? "starred" : ""} />
      </button>
      <span className="sep notphone" />
      <button title="文内搜索 · Ctrl F" onClick={showFind}>
        <Search />
      </button>
      <button
        className="border"
        onClick={() => pop({ kind: "cite", ids: [paper.id] })}
        title="引用文献"
      >
        <Quote />
        <span className="notphone">引用</span>
      </button>
      <button
        title="Typst 笔记"
        onClick={() => pop({ kind: "notebook", paper })}
      >
        <NotebookPen />
        <span className="notphone">笔记</span>
      </button>
      <JobButton queue={queue} onOpen={(pid,id)=>pid === paper.id ? goto(id) : read(pid,id)} />
      <button title="设置" onClick={() => pop({ kind: "preferences" })}>
        <Settings />
      </button>
    </header>
  );
  if (!doc)
    return (
      <div className="app">
        {header}
        <div className="empty">
          <BookOpen className="hero" />
          <h3>{paper.title}</h3>
          <p>这条记录还没有正文或摘要。添加原文后即可对照阅读。</p>
          <button
            className="primary"
            onClick={() => switchDoc(undefined, "main")}
          >
            添加原文
          </button>
          <button onClick={() => pop({ kind: "meta", paper })}>编辑题录</button>
        </div>
      </div>
    );
  return (
    <>
    {focused && <BookReader key={doc.id} doc={doc} pid={paper.id} title={paper.title} anchor={bookAnchor} regular={block => {
      initial.current = block;
      setBookTarget(block);
      setFocus(false);
    }} />}
    {/* Preserve the conversation (including unsent input), not the document DOM. */}
    <div
      style={focused ? {display: "none"} : undefined}
      className={"app reader " + (doc.part === "supp" ? "supp" : "")}
      onMouseDown={(e) => {
        if (!(e.target as Element).closest(".float,.toolpop,.trigger,dialog")) {
          if (popup !== "find") show("");
          choose(undefined);
          meaning("");
          lookup.current++;
        }
      }}
    >
      {!focused && header}
      <div className="main">
        {!focused && side && (
          <>
            <div className="scrim" onClick={() => toggleSide(false)} />
            <aside className="side">
              <div className="seg part">
                <button
                  className={doc.part !== "supp" ? "active" : ""}
                  onClick={() =>
                    switchDoc(
                      main ||
                      ds.find((d) => d.part === "abstract"),
                      "main",
                    )
                  }
                >
                  <FileText />
                  {revision && doc.part === "revision" ? "校订版" : revision && doc.part === "main" ? "初译版" :
                    doc.part === "abstract" && !main ? "摘要" : "正文"}
                </button>
                <button
                  className={doc.part === "supp" ? "active" : ""}
                  onClick={() => switchDoc(supp, "supp")}
                >
                  {supp ? <Files /> : <Plus />}Supplement
                </button>
              </div>
              {(ds.some(d => d.part === "version" || d.label) || ds.filter(d=>d.part === "supp").length > 1) &&
                <select className="editionSelector" aria-label="切换附件版本" value={doc.id}
                  title={editionName(doc)} onChange={e => goto(e.target.value)}>
                  {ds.map(d => <option key={d.id} value={d.id}>{editionName(d)}</option>)}
                </select>}
              <div className="tabs outlineTabs">
                {["目录", "图表", "批注"].map((x) => (
                  <button
                    className={tab === x ? "active" : ""}
                    key={x}
                    onClick={() => selectTab(x)}
                  >
                    {x}
                    {x !== "目录" && (
                      <small>{x === "图表" ? figs.length : notes.length}</small>
                    )}
                  </button>
                ))}
              </div>
              <button className="paperEvidence link" title="本篇证据卡"
                onClick={() => pop({ kind: "evidence", ids: [paper.id] })}>
                <BookMarked /> 本篇证据卡
              </button>
              {tab === "目录" ? (
                <nav className="grow scroll toc">
                  {sections.map((b) => {
                    const [n, title] = shorten(b);
                    return (
                      <button
                        key={b.id}
                        className={
                          (active === b.id ? "active " : "") +
                          (b.level === 2 ? "sub" : "")
                        }
                        title={b.en}
                        onClick={() => bookmarks && b.page ? jumpPdf(doc.id,{page:b.page,snippet:b.en}) : move(b.id)}
                      >
                        {n ? (
                          <span className="num">{n}</span>
                        ) : (
                          <BookMarked className="small" />
                        )}
                        <span>{title}</span>
                      </button>
                    );
                  })}
                </nav>
              ) : tab === "图表" ? (
                <div className="grow scroll thumbList">
                  {figs.length ? (
                    figs.map((b) => (
                      <button key={b.id} onClick={() => move(b.id)}>
                        {(b.img || b.crop) && (
                          <img src={asset(doc, b)} alt="" loading="lazy" />
                        )}
                        <span>{b.label || b.id}</span>
                        {tables.get(b.id) && (
                          <small className="truncate">
                            {tables.get(b.id)?.zh ||
                              tables.get(b.id)?.en ||
                              "数据表"}
                          </small>
                        )}
                      </button>
                    ))
                  ) : (
                    <div className="empty">
                      未提取单独图表
                      {pdf && (
                        <button
                          className="border"
                          onClick={() => {
                            pageView(1);
                            if (!screen()) toggleSide(false);
                          }}
                        >
                          查看原页
                        </button>
                      )}
                    </div>
                  )}
                </div>
              ) : (
                <div className="grow scroll pad">
                  {notes.length ? (
                    <>
                      {notes.map((n) => (
                        <div key={n.id} className="noteEntry">
                        <button
                          className="snippet"
                          onClick={() => n.pdfPage ? jumpPdf(n.did,{page:n.pdfPage,region:n.pdfRects?.[0]}) : goto(n.did, n.block)}
                        >
                          <small>
                            {n.part} · {n.label}
                          </small>
                          {highlighted(n) ? <mark className={n.color}>{n.quote.slice(0, 120)}</mark> : n.quote.slice(0, 120)}
                          <p>{n.text}</p>
                        </button>
                        <div className="row tight">
                          {highlighted(n) && <button className="link" disabled={historyActions.pending}
                            onClick={() => unmark(n, n.did)}>取消划线</button>}
                          <button disabled={historyActions.pending} onClick={() => {
                            if (doc.id !== n.did && translating) return toast("请等待本段翻译完成");
                            goto(n.did);
                            note(n);
                          }}>编辑批注</button>
                        </div>
                        </div>
                      ))}
                      <button className="link" onClick={exportNotes}>
                        <Download />
                        导出笔记与对话
                      </button>
                    </>
                  ) : (
                    <div className="empty">
                      <Highlighter className="hero" />
                      <p>在正文里选中文字，即可高亮或写下批注。</p>
                    </div>
                  )}
                </div>
              )}
              <div className="progress">
                <div className="row space">
                  <span className="truncate" title={editionName(doc)}>{name(doc)}阅读进度</span>
                  <b>
                    {page ? Math.round((100 * page) / doc.pages) : progress}%
                  </b>
                </div>
                <progress
                  max="100"
                  value={page ? (100 * page) / doc.pages : progress}
                />
                <div className="row space">
                  <select
                    aria-label="阅读状态"
                    value={paper.status}
                    onChange={(e) =>
                      edit(paper, { status: e.target.value }).catch((e) =>
                        toast(fail(e)),
                      )
                    }
                  >
                    {["未读", "在读", "已读"].map((s) => (
                      <option key={s}>{s}</option>
                    ))}
                  </select>
                  <button
                    title="编辑题录"
                    onClick={() => pop({ kind: "meta", paper })}
                  >
                    <PenLine className="small" />
                    题录
                  </button>
                </div>
              </div>
            </aside>
            <Split name="outline" />
          </>
        )}
        <section className={'workspace grow'+(direct?' pdfWorkspace':'')}>
          {!focused && <>
          <div className="tools row">
            <button title="切换目录" onClick={() => toggleSide(!side)}>
              <PanelLeft />
            </button>
            {book && <button className="link" title="专注阅读" aria-label="专注阅读" onClick={focusBook}>
              <BookOpen /><span className="notphone">专注阅读</span>
            </button>}
            <div className="seg modes">
              {layouts.map((l, i) => (
                <button
                  className={!page && layout === l ? "active" : ""}
                  key={l}
                  onClick={() => changeLayout(l)}
                >
                  {i === 0 ? <Columns2 /> : i === 1 ? <Rows2 /> : null}
                  {l}
                </button>
              ))}
            </div>
            {pdf && (
              <div className="pdfModes row">
                <button
                  title="原版 PDF"
                  className={page ? "active" : ""}
                  onClick={() => {
                    const id = here(true);
                    pageView(page ? 0 : doc.blocks.find(b => b.id === id)?.page || 1);
                  }}
                >
                  PDF
                </button>
                {!page && (
                  <button
                    title={comparing ? "收起对照面板" : "在正文上方展开 PDF 原页"}
                    aria-label={comparing ? "收起原版 PDF" : "展开原版 PDF"}
                    aria-expanded={comparing}
                    aria-controls={comparing ? "pdf-comparison" : undefined}
                    className={comparing ? "active" : "link"}
                    onClick={() => {
                      dismiss();
                      const anchor = here(true);
                      if (prefs.resume) {
                        localStorage.setItem("pdf-open:" + doc.id, comparing ? "0" : "1");
                        localStorage.setItem("pdf-block:" + doc.id, anchor);
                      }
                      preview(comparing ? "" : doc.id);
                      requestAnimationFrame(() => jump(anchor, false));
                    }}
                  >
                    对照{comparing ? <ChevronUp /> : <ChevronDown />}
                  </button>
                )}
              </div>
            )}
            <div className="grow" />
            {direct && <button className="link" title="切换 PDF 伴读" aria-pressed={companion} onClick={()=>openChat(!companion)}><PanelRight/>伴读</button>}
            {!page && <button className="link notphone" disabled={!!translating}
              title={batch ? "查看翻译进度" : "只补译缺失的段落"} onClick={all}>
              <Languages />{batch ? `翻译 ${batch.done}/${batch.total}` : "AI 翻译"}
            </button>}
            {!page && <div className="row fonttools desk">
              <button onClick={() => font(-1)} title="缩小字号">
                <Minus />
              </button>
              <span>{number}</span>
              <button onClick={() => font(1)} title="放大字号">
                <Plus />
              </button>
            </div>}
            <button
              className="trigger"
              title="更多操作"
              onClick={() => show(popup === "more" ? "" : "more")}
            >
              <MoreHorizontal />
            </button>
            {popup === "more" && (
              <div className="toolpop menu">
                <div className="row space">
                  <button onClick={() => font(-1)}>
                    <Minus />
                  </button>
                  {size} px
                  <button onClick={() => font(1)}>
                    <Plus />
                  </button>
                </div>
                <button onClick={all} disabled={!!translating}>
                  <Languages />
                  {batch ? `翻译进度 · ${batch.done}/${batch.total}` : `补译未译段落 · ${pending.length}`}
                </button>
                {!page && revision && main && (doc.part === "revision" || doc.part === "main") && (
                  <button disabled={!!translating} onClick={() => {
                    const next = doc.part === "revision" ? main : revision;
                    goto(next.id); setPage(0);
                  }}><BookOpen />{doc.part === "revision" ? "查看初译版" : "查看校订版"}</button>
                )}
                {flow.mapped && doc.part !== "revision" && <button onClick={() => {
                  const id = here();
                  show(""); flow.toggle();
                  requestAnimationFrame(() => jump(id, false));
                }}><Rows2/>{flow.raw ? "启用智能重排" : "显示原始提取文本"}</button>}
                {!!(missing || typesetting) && <button onClick={() => typesetMath()}>
                  <Languages />{typesetting ? `公式排版 · ${typesetting.done}/${typesetting.total}` : `AI 排版全部公式 · ${missing}`}
                </button>}
                {pdf && <button onClick={scanAll}><ScanLine/>{scanning ? `识别进度 · ${scanning.done}/${scanning.total}` : "整篇识别公式"}</button>}
                {!main && (
                  <button onClick={() => switchDoc(undefined, "main")}>
                    <FilePlus2 />
                    添加原文
                  </button>
                )}
                {ds.find((d) => d.part === "abstract") && main && (
                  <button
                    onClick={() =>
                      goto(ds.find((d) => d.part === "abstract")!.id)
                    }
                  >
                    <FileText />
                    文献摘要
                  </button>
                )}
                {doc.filename && (
                  <a
                    className="button"
                    href={`/api/docs/${doc.id}/file`}
                    target="_blank"
                    rel="noreferrer"
                  >
                    <ArrowUpRight />
                    打开原件
                  </a>
                )}
                <button onClick={() => pop({ kind: "related", paper })}>
                  <Search />
                  相关文献
                </button>
                <button onClick={exportNotes}>
                  <Download />
                  导出笔记与对话
                </button>
              </div>
            )}
            {popup === "find" && (
              <div className="toolpop row searchbar">
                <Search />
                <input
                  ref={find}
                  className="grow"
                  value={q}
                  placeholder="搜索原文和译文"
                  onChange={(e) => {
                    query(e.target.value);
                    hit(0);
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && matches.length)
                      hit((match + 1) % matches.length);
                  }}
                />
                <small>
                  {matches.length ? match + 1 : 0} / {matches.length}
                </small>
                <button
                  disabled={!matches.length}
                  onClick={() =>
                    hit((match + matches.length - 1) % matches.length)
                  }
                >
                  <ChevronUp />
                </button>
                <button
                  disabled={!matches.length}
                  onClick={() => hit((match + 1) % matches.length)}
                >
                  <ChevronDown />
                </button>
                <button
                  onClick={() => {
                    show("");
                    query("");
                  }}
                >
                  <X />
                </button>
              </div>
            )}
          </div>
          <div className="readerBody grow">
          <div className="pageColumn grow">
          {page > 0 && (
            <div className="row pagetools">
              <button title="上一页" disabled={page <= 1} onClick={() => pageView(page - 1, vision)}>
                <ChevronLeft />
              </button>
              <label className="pdfNumber"><span>第 </span>{page} / {doc.pages}<span> 页</span><select aria-label="跳转 PDF 页码" value={page} onChange={e=>pageView(Number(e.target.value),vision)}>
                {Array.from({length:doc.pages},(_,i)=><option key={i} value={i+1}>{i+1}</option>)}
              </select></label>
              <button
                title="下一页"
                disabled={page >= doc.pages}
                onClick={() => pageView(page + 1, vision)}
              >
                <ChevronRight />
              </button>
              {direct && <>
                <span className="sep"/>
                <button title="缩小 PDF" disabled={pdfZoom<=50} onClick={()=>scalePdf(pdfZoom-25)}><Minus/></button>
                <button title="适应宽度" onClick={()=>scalePdf(100)}>{pdfZoom===100?'适宽':pdfZoom+'%'}</button>
                <button title="放大 PDF" disabled={pdfZoom>=300} onClick={()=>scalePdf(pdfZoom+25)}><Plus/></button>
                <PaperSelector />
                <button className={drawing?'active':'border'} aria-pressed={drawing} aria-label="框选提问" title="框选图表或公式提问" onClick={()=>{
                  clearSelection();draw(!drawing);destination(undefined);
                  if (!screen()) openChat(false);
                }}><Scan/><span className="pdfAction">框选<span>提问</span></span></button>
              </>}
              <button
                className={vision ? "active" : "border"}
                aria-pressed={vision}
                aria-label="识别公式"
                title="识别公式"
                onClick={() => pageView(page, !vision)}
              >
                <ScanLine /><span className="pdfAction"><span>识别</span>公式</span>
              </button>
              <a className="pdfExternal"
                href={`/api/docs/${doc.id}/file#page=${page}`}
                target="_blank"
                rel="noreferrer"
              >
                在浏览器打开 ↗
              </a>
            </div>
          )}
          <div className={"readingArea grow" + (comparing ? " comparing" : "")}>
            {comparing && (
              <PdfDrawer
                key={doc.id}
                doc={doc}
                view={view}
                anchors={flow.anchors}
                figures={flow.data?.figures}
                jump={jump}
              />
            )}
          <div
            className="grow scroll viewport"
            ref={view}
            onScroll={() => {
              scroll();
              if (chosen) choose(undefined);
            }}
            onMouseUp={capture}
            onKeyUp={(e) => {
              if (e.shiftKey) capture();
            }}
            onTouchEnd={() => setTimeout(capture, 120)}
          >
            {page && vision ? (
              <Vision
                key={`${doc.id}:${page}`}
                doc={doc.id}
                page={page}
                items={formulas.items}
                review={review}
                scanAll={scanAll}
                progress={scanning && `${scanning.done}/${scanning.total}`}
                reload={formulas.reload}
                close={() => pageView(page)}
                go={(n) => pageView(n, true)}
              />
            ) : page ? (
              <PdfPages key={doc.id} doc={doc} view={view} current={page} onPage={setPage} dest={dest}
                edit={note} onOutline={setOutline}
                zoom={pdfZoom} drawing={drawing} clip={clip} onClip={c=>{setClip(c);draw(false);openChat(true)}} />
            ) : (
              <div
                className={
                  "pages " + (doc.part === "revision" ? "revised " : "") +
                  (isSingle ? "single" : "") +
                  (layout === "上下" ? " stacked" : "")
                }
                style={{ "--sz": size + "px" } as CSSProperties}
              >
                {!flow.raw && flow.loading && <p className="reflowNote">正在本机分析栏序、公式和图注…</p>}
                {!flow.raw && flow.error && <p className="reflowNote">重排未完成，显示原始文本。{flow.error}</p>}
                {unplaced.map(pageMath)}
                {bookStart > 0 && <button className="link" onClick={() => move(doc.blocks[bookStart - bookLimit].id)}>
                  <ChevronLeft />上一组段落
                </button>}
                {visible.map(function renderBlock(b, i, blocks, nested = false): ReactNode {
                  if (!nested && grouped.has(b.id)) return null;
                  const labels = groups.get(b.id);
                  const saved = byBlock.get(b.id);
                  const bn = doc.notes.filter((n) => n.block === b.id),
                    table = tables.get(b.id),
                    heading = b.kind === "heading",
                    ref = b.kind === "reference";
                  const equations = tools.get(b.id);
                  const keepText = !hidden.has(b.id) || bn.length || q.trim() || heading || ref || b.crop || b.img;
                  const mathTools = equations && <EquationTools entries={equations} busy={!!typesetting}
                    run={typesetMath} open={n => pageView(n, true)} />;
                  const enParts = b.en.split("\n\n");
                  const align =
                    layout === "双栏" &&
                    !table && !spans.has("en:" + b.id) && !spans.has("zh:" + b.id) &&
                    b.kind === "text" &&
                    enParts.length > 1 &&
                    enParts.length === b.zh.split("\n\n").length;
                  function col(lang: "en" | "zh") {
                    if (
                      (lang === "en" && layout === "中文" && b.zh) ||
                      (lang === "zh" && layout === "原文")
                    )
                      return null;
                    if (lang === "zh" && !b.zh && heading) return null;
                    const source = (table || b)[lang] || "";
                    const renderText = (value: string, offset = 0) => (
                      <Text
                        value={value}
                        offset={offset}
                        q={q.trim()}
                        math={!table ? spans.get(lang + ":" + b.id) : undefined}
                        marks={bn.filter((n) => n.side === lang)}
                        refs={ref || b.kind === "title" ? [] : refs}
                        linkSources={ref}
                        jump={citeJump}
                        edit={note}
                      />
                    );
                    return (
                      <div className={"col " + lang} key={lang}>
                        {source ? (
                          <div
                            className="prose"
                            data-side={lang}
                            data-id={b.id}
                            lang={lang === "en" ? "en" : "zh-CN"}
                          >
                            {align
                              ? Array.from(
                                  source.matchAll(/[\s\S]+?(?:\n\n|$)/g),
                                  (part) => (
                                    <span key={part.index}>
                                      {renderText(part[0], part.index)}
                                    </span>
                                  ),
                                )
                              : renderText(source)}
                          </div>
                        ) : lang === "zh" && b.en && !flow.fragments.has(b.id) ? (
                          <div className="untranslated">
                            <button
                              className="link border"
                              disabled={!!translating || !!batch}
                              onClick={() => translate(b)}
                            >
                              {translating === b.id ? (
                                <>
                                  <LoaderCircle className="spin" />
                                  翻译中…
                                </>
                              ) : (
                                <>
                                  <Languages />
                                  翻译此段
                                </>
                              )}
                            </button>
                            <small>{cfg.active}</small>
                          </div>
                        ) : null}
                      </div>
                    );
                  }
                  const content = (
                    <div
                      data-item={b.id}
                      id={"b-" + b.id}
                      className={
                        heading
                          ? "heading " + (b.level === 2 ? "subhead" : "")
                          : ref
                            ? "refblock"
                            : "paperblock " + b.kind
                      }
                    >
                      {heading ? (
                        <>
                          {col("en")}
                          {col("zh")}
                        </>
                      ) : ref ? (
                        <>
                          {!/^\s*(?:\[\d+\]|\d+[.)]\s)/.test(b.en) && (
                            <span className="refnum">{b.label || i + 1}</span>
                          )}
                          {col("en")}
                          <button
                            title="批注此条"
                            onClick={() => note(emptyNote(b.id))}
                          >
                            <MessageSquarePlus />
                          </button>
                        </>
                      ) : (
                        <>
                          <div className="bar row">
                            <span className="code">{b.label || b.id}</span>
                            {b.page && (
                              <button
                                className="mini"
                                title="对应原页"
                                onClick={() => pdf && pageView(b.page!)}
                              >
                                p. {b.page}
                              </button>
                            )}
                            <span className="grow truncate">
                              {b.model
                                ? "译文 · " + b.model
                                : b.kind === "title"
                                  ? pretty(paper)
                                  : ""}
                            </span>
                            {b.zh && (
                              <span className="paired notphone">
                                {layout === "原文"
                                  ? "EN"
                                  : layout === "中文"
                                    ? "中文"
                                    : "EN  /  中文"}
                              </span>
                            )}
                            <button
                              title="整段批注"
                              onClick={() => note(emptyNote(b.id))}
                            >
                              <MessageSquarePlus />
                              批注{bn.length || ""}
                            </button>
                          </div>
                          {(b.img || b.crop || b.kind === "page") && (
                            <button
                              className={comparing && b.crop ? "figureLink link" : "figure"}
                              onClick={() => enlarge(asset(doc, b))}
                            >
                              {comparing && b.crop ? "放大插图" : (
                                <img
                                  src={asset(doc, b)}
                                  loading="lazy"
                                  alt={b.label}
                                  width={book ? (b as BookBlock).width : undefined}
                                  height={book ? (b as BookBlock).height : undefined}
                                />
                              )}
                              <Maximize2 />
                            </button>
                          )}
                          {table && (
                            <PaperTable
                              block={b}
                              table={table}
                              marks={bn}
                              query={q.trim()}
                              edit={note}
                            />
                          )}
                          {(!table || table.en || table.zh) && (
                            <div
                              className={align ? "pair aligned" : "pair"}
                              style={
                                align
                                  ? ({
                                      "--rows": enParts.length,
                                    } as CSSProperties)
                                  : undefined
                              }
                            >
                              {col("en")}
                              {col("zh")}
                              {layout === "双栏" && <Split name="languages" tabIndex={i === blocks.findIndex(x => !["heading","reference"].includes(x.kind)) ? 0 : -1} />}
                            </div>
                          )}
                          {labels && (
                            <details className="figureLabels">
                              <summary>图内文字 · {labels.length}</summary>
                              {labels.map(index => renderBlock(blocks[index], index, blocks, true))}
                            </details>
                          )}
                        </>
                      )}
                      {mathTools}
                      {bn.length > 0 && (
                        <div className="saved">
                          {bn.map((n) => (
                            <button key={n.id} onClick={() => note(n)}>
                              {highlighted(n) ? <mark className={n.color}>　</mark> : <MessageSquarePlus className="small"/>}
                              <span className="truncate">
                                {n.text || n.quote}
                              </span>
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                  return (
                    <Fragment key={b.id}>
                      {saved && pageMath(saved)}
                      {!keepText && <div id={"b-"+b.id} data-item={b.id}>{mathTools}</div>}
                      {!!keepText && content}
                    </Fragment>
                  );
                })}
                <div className="endmark">
                  {book && bookStart + bookLimit < doc.blocks.length ? (
                    <button className="link" onClick={() => move(doc.blocks[bookStart + bookLimit].id)}>
                      下一组段落<ChevronRight />
                    </button>
                  ) : `${name(doc)}结束 · `}
                  <button
                    className="link"
                    onClick={() => bookStart ? move(doc.blocks[0].id) : (view.current!.scrollTop = 0)}
                  >
                    回到开头
                  </button>
                </div>
              </div>
            )}
          </div>
          </div>
          {back && (
            <button
              className="return border"
              onClick={() => {
                move(back);
                previous("");
              }}
            >
              <ArrowLeft />
              返回引文
            </button>
          )}
          </div>
          {direct && companion && <Split name="companion"/>}
          {direct && <PdfChat key={doc.id} paper={paper} doc={doc} page={page} visible={companion} close={()=>openChat(false)}
            quote={quote?.pdfPage ? quote : null} clip={clip} clear={clearSelection} jump={jumpPdf} update={updateChats}/>}
          </div>
          </>}
          {!page && <ChatBox
            paper={paper}
            doc={doc}
            current={here}
            selection={quote?.pdfPage ? null : quote}
            clear={() => setQuote(null)}
            goto={goto}
            jumpPdf={jumpPdf}
            update={updateChats}
          />}
        </section>
      </div>
      {chosen && (
        <div
          className="float"
          style={{
            left: Math.max(
              8,
              Math.min(window.innerWidth - 422, chosen.x - 203),
            ),
            top: Math.max(
              8,
              Math.min(window.innerHeight - (def ? 245 : 65), chosen.y),
            ),
          }}
          onMouseDown={(e) => {
            if ((e.target as Element).closest("button")) e.preventDefault();
          }}
        >
          <div className="row tight">
            <button disabled={historyActions.pending} onClick={() => saveNote(chosen.mark)} title="高亮">
              <Highlighter />
            </button>
            <button onClick={() => note(chosen.mark)}>
              <MessageSquarePlus />
              批注
            </button>
            <button title="存为证据卡" className="saveEvidence" onClick={() => {
              const { quote, side, block, pdfPage } = chosen.mark;
              pop({ kind: "evidence", evidence: { pid: paper.id, doc: doc.id, side, quote, offset: chosen.offset,
                block: pdfPage ? "" : block, page: pdfPage ?? null, region: null } });
              dismiss();
              window.getSelection()?.removeAllRanges();
            }}><BookMarked /><span>证据</span></button>
            <button onClick={lookupWord}>
              <Languages />
              翻译
            </button>
            <button title="朗读" onClick={() => speak(chosen.mark.quote)}>
              <Volume2 />
            </button>
            <button
              onClick={() => {
                setQuote(chosen.mark);
                if (chosen.mark.pdfPage) {setClip(undefined);openChat(true)}
                dismiss();
                window.getSelection()?.removeAllRanges();
              }}
            >
              <Sparkles />问 AI
            </button>
            <button
              title="复制"
              onClick={() =>
                navigator.clipboard.writeText(chosen.mark.quote).then(() => {
                  dismiss();
                  toast("已复制");
                })
              }
            >
              <Copy />
            </button>
          </div>
          {def && (
            <div className="definition scroll">
              <b>{chosen.mark.quote.slice(0, 80)}</b>
              {ipa && (
                <span className="phonetics" title="eSpeak NG 美式发音">
                  {" "}
                  /{ipa}/
                </span>
              )}
              <p>{def}</p>
              <small>{provider}</small>
            </div>
          )}
        </div>
      )}
      {draft && (
        <Modal
          title={draft.id ? "编辑批注" : "添加批注"}
          close={() => { if (!historyActions.pending) { note(null); setMarkError(""); } }}
        >
          <div className="stack">
            {draft.quote && (
              <div className="notequote scroll">{draft.quote}</div>
            )}
            <textarea
              autoFocus
              rows={4}
              disabled={historyActions.pending}
              placeholder="写下你的想法…"
              value={draft.text}
              onKeyDown={(e) => {
                if (e.key === "Enter" && (e.metaKey || e.ctrlKey))
                  saveNote(draft);
              }}
              onChange={(e) => note({ ...draft, text: e.target.value })}
            />
            <div className="row">
              {["gold", "mint", "blue", "rose"].map((c) => (
                <button
                  key={c}
                  className={"swatch " + c}
                  onClick={() => note({ ...draft, color: c })}
                >
                  {c === draft.color && <Check />}
                </button>
              ))}
            </div>
            {markError && <p role="alert" className="error">{markError}</p>}
            <div className="row wrap tight markActions">
              {originalMark && highlighted(originalMark) && (
                <button className="border removeHighlight" disabled={historyActions.pending} onClick={() => unmark(draft)}>
                  取消划线
                </button>
              )}
              {originalMark && (originalMark.text.trim() || !highlighted(originalMark)) && (
                <button className="danger" disabled={historyActions.pending} onClick={() => saveNote(draft, true)}>
                  <Trash2 />删除批注
                </button>
              )}
              <div className="grow" />
              <button
                className="primary"
                disabled={historyActions.pending || (!highlighted(draft) && !draft.text.trim())}
                onClick={() => saveNote(draft)}
              >
                保存批注
              </button>
            </div>
          </div>
        </Modal>
      )}
      {image && <FigureViewer src={image} close={() => enlarge("")} />}
    </div>
    </>
  );
}
