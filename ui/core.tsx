import {
  createContext,
  useContext,
  useEffect,
  useRef,
  type ReactNode,
} from "react";
import { X, LoaderCircle } from "lucide-react";

export type Block = {
  id: string;
  kind: string;
  en: string;
  zh: string;
  label: string;
  level?: number;
  nav?: string;
  img?: string;
  crop?: string;
  page?: number;
  model?: string;
};
export type Mark = {
  bookmark?: boolean;
  bookOffset?: number;
  pdfPage?: number;
  pdfRects?: PdfBox[];
  id?: string;
  block: string;
  side: "en" | "zh";
  quote: string;
  start: number;
  end: number;
  color: string;
  text: string;
  created?: number;
};
export type Doc = {
  id: string;
  part: string;
  label?: string;
  source?: string;
  filename: string;
  blocks: Block[];
  pages: number;
  notes: Mark[];
};
export type Chat = {
  page?: number;
  scope?: "selection" | "paper" | "page" | "image";
  partial?: boolean;
  pdfSources?: { page: number; snippet: string }[];
  region?: PdfBox | null;
  id: string;
  doc: string;
  block: string;
  quote: string;
  question: string;
  answer: string;
  model: string;
  sources: string[];
};
export type PdfBox = [number, number, number, number];
export const publicationTypes = {
  journal: "期刊论文", conference: "会议论文", preprint: "预印本", book: "专著",
  chapter: "书籍章节", phdthesis: "博士论文", mastersthesis: "硕士论文", thesis: "学位论文",
  report: "技术报告", web: "网页", other: "其他",
};
export type JournalInfo = {
  name: string; factor: string; year: string; source: string;
};
export type Paper = {
  itemType: keyof typeof publicationTypes;
  citeKey: string;
  publisher: string;
  archive: string;
  eprint: string;
  id: string;
  title: string;
  authors: string;
  journal: string;
  year: string;
  url: string;
  published: string;
  impactFactor: string;
  impactYear: string;
  impactSource: string;
  journalInfo?: JournalInfo | null;
  coverId: string;
  coverKind: "journal" | "issue" | "";
  doi: string;
  volume: string;
  issue: string;
  pages: string;
  abstract: string;
  collection: string;
  bookCollection?: string;
  tags: string[];
  status: string;
  favorite: boolean;
  opened: number;
  created: number;
  noteCount: number;
  docs: Doc[];
  chats: Chat[];
  relation?: string;
};
export type Config = {
  mode: "api";
  model: string;
  base: string;
  active: string;
  hasKey: boolean;
  shared?: boolean;
  context: number | null;
  output: number | null;
  manual: boolean;
  configured: boolean;
};
export const modelTarget = ({mode, base, model}: Config) => ({mode, base, model});
export const modelHint = (cfg: Config) => cfg.shared ? "请先在主库配置 API，再刷新此页。" : "请先在文献库左下角配置 API。";
export type Preferences = {
  startup: "recent" | "library";
  sort: string;
  layout: "双栏" | "上下" | "原文" | "中文";
  size: number;
  resume: boolean;
  style: string;
  citeMode: "library" | "list" | "last";
  includeUrl: boolean;
  proxyMode: "system" | "direct" | "manual";
  proxy: string;
};
export type Suggestion = {
  pid: string;
  doi: string;
  fields: Partial<Pick<Paper, "authors" | "journal" | "year" | "volume" | "issue" | "pages" | "published" | "url" | "abstract">>;
  filename: string;
};
export type Project = { id: string; name: string; ids: string[] };
export type Popup = {
  bookCollection?: string;
  booksAdded?: () => void;
  evidence?: import("./Evidence").Anchor;
  compare?: boolean;
  capture?: import("./capture").Capture;
  project?: string;
  kind:
    | "atlas"
    | "research"
    | "evidence"
    | "settings"
    | "preferences"
    | "notebook"
    | "cite"
    | "add"
    | "intake"
    | "suggestions"
    | "meta"
    | "related"
    | "attach";
  paper?: Paper;
  ids?: string[];
  files?: File[];
  suggestions?: Suggestion[];
  tags?: string[];
  part?: string;
  collection?: string;
};
export type Context = {
  papers: Paper[];
  folders: string[];
  projects: Project[];
  cfg: Config;
  prefs: Preferences;
  setPrefs: (p: Preferences) => void;
  setCfg: (c: Config) => void;
  toast: (s: string) => void;
  refresh: () => Promise<void>;
  edit: (p: Paper, changes: Partial<Paper>) => Promise<void>;
  pop: (m: Popup | null) => void;
  read: (id: string, doc?: string) => void;
};
export const Desk = createContext<Context>(null!);
export const useDesk = () => useContext(Desk);
export const fail = (e: unknown) =>
  e instanceof Error ? e.message : "操作未完成";
export const filetypes = ".pdf,.txt,.md,.html,.htm,.docx,.epub,.equb,.mobi,.cbz";
export const bookTypes = ".epub,.equb,.mobi,.cbz";
export const bookFile = (filename: string) => /\.(epub|equb|mobi|cbz)$/i.test(filename);
export const bookDoc = (paper: Paper) => paper.docs.find(d => d.part === "main" && bookFile(d.filename));
export const onShelf = (paper: Paper) => !!bookDoc(paper);
export async function request(path: string, data?: unknown, method?: string) {
  const form = data instanceof FormData;
  const r = await fetch("/api/" + path, {
    method: method || (data === undefined ? "GET" : "POST"),
    headers: {
      "X-Pixnix": "1",
      ...(!form && data !== undefined
        ? { "Content-Type": "application/json" }
        : {}),
    },
    body: form ? data : JSON.stringify(data),
  });
  if (!r.ok) {
    const e = await r.json().catch(() => null);
    throw Error(
      typeof e?.detail === "string"
        ? e.detail
        : e?.detail?.[0]?.msg || "请求失败 · " + r.status,
    );
  }
  return r;
}
export async function api<T = unknown>(
  path: string,
  data?: unknown,
  method?: string,
): Promise<T> {
  return (await request(path, data, method)).json();
}
export function save(blob: Blob, name: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 20000);
}
export async function download(path: string, data: unknown, name: string) {
  save(await (await request(path, data)).blob(), name);
}
export function Modal({
  title,
  children,
  close,
  wide = false,
}: {
  title: string;
  children: ReactNode;
  close: () => void;
  wide?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current!;
    el.showModal();
    return () => el.close();
  }, []);
  return (
    <dialog
      ref={ref}
      className={wide ? "wide" : ""}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
      onClick={(e) => {
        if (e.target === ref.current) close();
      }}
    >
      <div className="sheet">
        <div className="row space modalhead">
          <h2>{title}</h2>
          <button aria-label="关闭" onClick={close}>
            <X />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  );
}
export function Busy({ text = "处理中…" }: { text?: string }) {
  return (
    <div className="busy row">
      <LoaderCircle className="spin" />
      {text}
    </div>
  );
}
export function Logo() {
  return (
    <a className="logo row" href="#/library">
      <img src="/mark.svg" alt="" />
      Pixnix
    </a>
  );
}
export function pretty(p: Paper) {
  return [p.journal, p.year].filter(Boolean).join(" · ");
}
export function stamp(sec: number) {
  return new Date(sec * 1000).toLocaleDateString("zh-CN", {
    month: "short",
    day: "numeric",
  });
}
