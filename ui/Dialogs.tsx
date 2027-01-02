import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  UploadCloud,
  Search,
  Plus,
  Check,
  Download,
  FileText,
  Copy,
  FileUp,
} from "lucide-react";
import {
  api,
  download,
  fail,
  Modal,
  useDesk,
  filetypes,
  bookTypes,
  bookFile,
  onShelf,
  pretty,
  Busy,
  publicationTypes,
  type Popup,
  type Paper,
} from "./core";
import "./dialogs.css";
import type { Capture } from "./capture";
import Settings from "./ModelSettings";
import PreferencePanel from "./Preferences";
import Notebook from "./Notebook";
import Evidence from "./Evidence";
import Research from "./Research";
import { CoverField, coverPayload, type CoverChoice } from "./Journal";
import MetadataMatch from "./MetadataMatch";
import { importFiles } from "./importFiles";
import { bookFolders } from "./BookShelf";
import Intake, { doi, Enrich } from "./Intake";

export default function Dialogs({ modal: m }: { modal: Popup }) {
  const { pop, papers, refresh, toast } = useDesk();
  if (m.kind === "research" || m.kind === "atlas") return <Research atlas={m.kind === "atlas"} ids={m.ids} project={m.project} />;
  if (m.kind === "evidence") return <Evidence initial={m.evidence} ids={m.ids} compare={m.compare} />;
  if (m.kind === "suggestions") {
    const next = () => pop(m.files?.length ? { kind: "intake", files: m.files, collection: m.collection, tags: m.tags, project: m.project } : null);
    return <Enrich papers={papers} suggestions={m.suggestions} close={next}
      finish={() => { refresh().catch(e => toast(fail(e))).finally(next); }} />;
  }
  if (m.kind === "intake") return (
    <Intake project={m.project} files={m.files || []} papers={papers} collection={m.collection || ""} tags={m.tags || []}
      close={() => pop(null)} finish={() => { pop(null); refresh().catch(e => toast(fail(e))); }} />
  );
  const title = {
    settings: "配置模型",
    preferences: "设置",
    notebook: "Typst 笔记",
    cite: "引用与导出",
    add: m.bookCollection !== undefined ? "导入电子书" : "添加文献",
    attach: m.part === "supp" ? "添加补充材料" : m.part === "version" ? "添加正文版本" : "添加论文正文",
    meta: m.capture ? "核对网页题录" : "编辑题录",
    related: "相关文献",
  }[m.kind];
  return (
    <Modal title={title} close={() => pop(null)} wide={m.kind !== "attach"}>
      {m.kind === "preferences" ? (
        <PreferencePanel />
      ) : m.kind === "notebook" ? (
        <Notebook key={m.paper!.id} paper={m.paper!} />
      ) : m.kind === "settings" ? (
        <Settings />
      ) : m.kind === "cite" ? (
        <Cite ids={m.ids!} />
      ) : m.kind === "meta" ? (
        <Metadata paper={m.paper} capture={m.capture} />
      ) : m.kind === "related" ? (
        <Discover current={m.paper} />
      ) : (
        <Import modal={m} />
      )}
    </Modal>
  );
}
function Import({ modal: m }: { modal: Popup }) {
  const [tab, set] = useState("本地文件"),
    [folder, group] = useState(m.bookCollection ?? m.collection ?? ""),
    [label, setLabel] = useState(""),
    [source, setSource] = useState(""),
    [work, busy] = useState(""),
    [error, err] = useState(""),
    [over, drag] = useState(false);
  const { refresh, pop, toast, read, projects } = useDesk(),
    att = m.kind === "attach",
    shelf = m.bookCollection !== undefined,
    input = useRef<HTMLInputElement>(null);
  async function upload(files: FileList | null) {
    if (!files?.length || work) return;
    err("");
    const all = Array.from(files);
    if (shelf && all.some(f => !bookFile(f.name))) {
      err("书架支持 EPUB、MOBI 和 CBZ，其他文件请从文献库导入。");
      if (input.current) input.current.value = "";
      return;
    }
    const pdfs = att ? [] : all.filter(f => /\.pdf$/i.test(f.name));
    const others = all.filter(f => !pdfs.includes(f));
    if (pdfs.length && !others.length) {
      pop({ kind: "intake", files: pdfs, collection: folder, project: m.project });
      return;
    }
    const { info, last, failures, suggestions } = await importFiles(
      others,
      folder,
      busy,
      att ? { pid: m.paper!.id, part: m.part!, label, source,
        expectedMain: m.paper!.docs.find(d => d.part === "main")?.id } : undefined,
      [], m.project, shelf ? folder : "",
    );
    busy("");
    if (input.current) input.current.value = "";
    await refresh();
    if (suggestions.length) {
      toast([info, ...failures].join(" · "));
      pop({ kind: "suggestions", suggestions, files: pdfs, collection: folder, project: m.project });
      return;
    }
    if (pdfs.length) {
      toast([info, ...failures].join(" · "));
      pop({ kind: "intake", files: pdfs, collection: folder, project: m.project });
      return;
    }
    if (failures.length) err([info, ...failures].join("\n"));
    else {
      pop(null);
      toast(info);
      if (last && !att && all.every(f => bookFile(f.name))) m.booksAdded?.();
      if (last && all.length === 1 && !att && !shelf) read(last);
      if (att && m.paper && location.hash.startsWith("#/read/")) {
        const fresh = await api<Paper>("papers/" + m.paper.id);
        const did = fresh.docs.find(d => d.part === m.part && !m.paper!.docs.some(old => old.id === d.id))?.id;
        if (did) {
          localStorage.setItem("doc:" + m.paper.id, did);
          read(m.paper.id, did);
        }
      }
    }
  }
  return (
    <div className="stack">
      {m.project && <p className="info">新文献加入项目：{projects.find(p => p.id === m.project)?.name}</p>}
      {!att && !shelf && (
        <div className="tabs">
          {["本地文件", "DOI / 关键词", "手动录入"].map((t) => (
            <button
              key={t}
              disabled={!!work}
              onClick={() => {
                set(t);
                err("");
              }}
              className={t === tab ? "active" : ""}
            >
              {t}
            </button>
          ))}
        </div>
      )}
      {att && <>
        <label className="field">附件名称（可选）
          <input maxLength={100} value={label} onChange={e=>setLabel(e.target.value)} placeholder="例如：arXiv v1、出版社定稿或附图"/>
        </label>
        <label className="field">来源网址（可选）
          <input maxLength={2048} value={source} onChange={e=>setSource(e.target.value)} placeholder="https://…"/>
        </label>
        <p className="note">选择文件即附加，原件与批注不会被覆盖。</p>
      </>}
      {tab === "手动录入" ? (
        <Metadata folder={folder} project={m.project} />
      ) : tab !== "本地文件" ? (
        <Discover folder={folder} project={m.project} />
      ) : (
        <>
          <button
            className={"drop " + (over ? "over" : "")}
            disabled={!!work}
            onDragOver={(e) => {
              e.preventDefault();
              drag(true);
            }}
            onDragLeave={() => drag(false)}
            onDrop={(e) => {
              e.preventDefault();
              drag(false);
              upload(e.dataTransfer.files);
            }}
            onClick={() => input.current?.click()}
          >
            <UploadCloud />
            <b>拖放文件到这里，或点击选择</b>
            <span>
              {shelf ? "EPUB · MOBI · CBZ" : <>PDF · EPUB · MOBI · CBZ · DOCX · TXT · Markdown · HTML{!att && " · BibTeX · RIS"}</>}
            </span>
          </button>
          <input
            type="file"
            ref={input}
            hidden
            accept={shelf ? bookTypes : filetypes + (att ? "" : ",.ris,.bib")}
            multiple={!att}
            onChange={(e) => upload(e.target.files)}
          />
          {att ? (
            <p className="info">将关联到《{m.paper!.title}》，不更改源文件。</p>
          ) : (
            <label className="field">
              {shelf ? "书籍分类" : "文献分类"}
              <input
                list="folders"
                placeholder={shelf ? "例如：小说、武侠、漫画" : "未分类，可输入多级路径"}
                value={folder}
                onChange={(e) => group(e.target.value)}
              />
              <Folders books={shelf}/>
            </label>
          )}
          <p className="note">
            {!att && !shelf && "PDF 会先进入智能收件箱；电子书进入独立书架。"}
            电子书支持未加密的 EPUB（含 .equb）、MOBI 和 CBZ 漫画。文件保存在本机，扫描版需 OCR 才能划词。单个文件上限 95 MB。
          </p>
          {work && <Busy text={work} />}
          {error && <p className="error">{error}</p>}
        </>
      )}
    </div>
  );
}
function Folders({ books = false }: {books?: boolean}) {
  const { folders, papers } = useDesk();
  return (
    <datalist id="folders">
      {(books ? bookFolders(papers) : folders).map((f) => (
        <option key={f} value={f} />
      ))}
    </datalist>
  );
}
function Metadata({ paper: p, folder, project, capture }: {
  paper?: Paper; folder?: string; project?: string; capture?: Capture;
}) {
  const { refresh, pop, toast, projects, papers, read } = useDesk(),
    [destination, assign] = useState(project),
    [error, err] = useState(""),
    [work, busy] = useState(false);
  const [values, set] = useState<Partial<Paper>>(
    p || capture || { collection: folder || "" },
  );
  const [cover, setCover] = useState<CoverChoice>();
  const key = capture && doi(values.doi);
  const duplicate = key ? papers.find(x => doi(x.doi) === key) : undefined;
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (duplicate || work) return;
    busy(true);
    try {
      const data = Object.fromEntries(new FormData(e.currentTarget));
      const coverEdit = await coverPayload(cover, p?.coverId || "");
      await api(
        p ? "papers/" + p.id : "papers",
        {
          ...data,
          coverEdit,
          project: destination,
          tags: [
            ...new Set(
              String(data.tags)
                .split(/[,，]/)
                .map((t) => t.trim())
                .filter(Boolean),
            ),
          ],
        },
        p ? "PATCH" : "POST",
      );
      await refresh();
      pop(null);
      toast("文献已保存");
    } catch (e) {
      err(fail(e));
    } finally {
      busy(false);
    }
  }
  async function fetchDoi() {
    if (!values.doi) return;
    busy(true);
    err("");
    try {
      const key = doi(values.doi);
      if (!key) throw Error("请填写有效的 DOI 或 DOI 链接");
      const results = await api<Paper[]>("discover", { query: key });
      const x = results.find(item => doi(item.doi) === key);
      if (!x) throw Error("未找到相同 DOI 的题录");
      set(old => {
        if (doi(old.doi) !== key) return old;
        const next = { ...old };
        for (const k of ["title", "authors", "journal", "year", "url", "published",
          "volume", "issue", "pages", "abstract"] as const) {
          if (next[k]?.trim() || !x[k]?.trim()) continue;
          if (k === "published" && next.year && x[k].slice(0, 4) !== next.year) continue;
          next[k] = x[k].trim();
        }
        return next;
      });
    } catch (e) {
      err(fail(e));
    } finally {
      busy(false);
    }
  }
  function field(k: keyof Paper, label: string, full = false, hint = "") {
    return (
      <label className={"field " + (full ? "full" : "")}>
        {label}
        <input
          name={k}
          list={k === "collection" || k === "bookCollection" ? "folders" : k === "journal" && (!values.itemType || values.itemType === "journal") ? "journalNames" : undefined}
          value={String(values[k] || "")}
          placeholder={hint}
          required={k === "title"}
          onChange={(e) => {
            const value = e.target.value;
            const next = { ...values, [k]: value };
            if (k === "published" && /^\d{4}/.test(value))
              next.year = value.slice(0, 4);
            if (k === "year" && values.published && /^\d{4}$/.test(value))
              next.published = value + values.published.slice(4);
            set(next);
          }}
        />
      </label>
    );
  }
  return (
    <form onSubmit={submit} className={capture ? "captureReview" : undefined}>
      <div className="grid">
        {capture && <>
          <div className="full info">来源：{new URL(capture.url!).host}。题录由网页提供，核对后再保存。未下载附件。
            {capture.pdf && <a className="button link" href={capture.pdf} target="_blank" rel="noreferrer">
              查看 PDF · {new URL(capture.pdf).host}
            </a>}
          </div>
          <label className="field full">加入研究项目
            <select value={destination || ""} onChange={e => assign(e.target.value)}>
              <option value="">暂不加入</option>
              {projects.map(g => <option value={g.id} key={g.id}>{g.name}</option>)}
            </select>
          </label>
          {duplicate && <div className="full info" role="status">
            库内已有相同 DOI：{duplicate.title}。不会覆盖原记录。
            {duplicate.docs.length > 0 && <button className="link" type="button" onClick={() => read(duplicate.id)}>打开已有文献</button>}
            {destination && <button type="button" disabled={work} className="link" onClick={async () => {
              busy(true);
              try {
                await api(`projects/${destination}/members`, { ids: [duplicate.id], action: "add" });
                await refresh(); pop(null); toast("已有文献已加入项目，题录未改动");
              } catch (e) { err(fail(e)); }
              finally { busy(false); }
            }}>仅将已有文献加入项目</button>}
          </div>}
        </>}
        <div className="full row doirow">
          {field("doi", "DOI", false, "10.…")}
          <button
            type="button"
            className="border"
            disabled={!values.doi || work}
            onClick={fetchDoi}
          >
            <Search />
            在线补全
          </button>
        </div>
        <MetadataMatch paper={values} disabled={work} apply={patch=>set(old=>({...old,...patch}))}/>
        {field("title", "标题 *", true)}
        {field("authors", "作者", true, "多位作者用英文分号分隔")}
        <label className="field">文献类型
          <select name="itemType" value={values.itemType || "journal"}
            onChange={e=>set({...values,itemType:e.target.value as Paper["itemType"]})}>
            {Object.entries(publicationTypes).map(([k,label]) => <option key={k} value={k}>{label}</option>)}
          </select>
        </label>
        {field("citeKey", "BibTeX 引用键", false, "例如 Lee:2025")}
        {field("journal", values.itemType === "conference" ? "会议论文集" : "出版物 / 期刊")}
        {field("publisher", "出版机构 / 学校")}
        {values.itemType === "preprint" && <>
          {field("archive", "预印本平台", false, "arXiv")}
          {field("eprint", "预印本编号", false, "1511.06464v4")}
        </>}
        {field("url", "网址", false, "https://…")}
        {field("year", "年份")}
        {field("published", "发表日期", false, "YYYY、YYYY-MM 或 YYYY-MM-DD")}
        <div className="grid">
          {field("volume", "卷次")}
          {field("issue", "期刊号")}
        </div>
        {field("pages", "页码")}
        {(!values.itemType || values.itemType === "journal" || p?.coverId || p?.impactFactor) && <>
          <CoverField paper={values} choice={cover} change={setCover} disabled={work}/>
          {field("impactFactor", "期刊影响因子（IF）", false, "可选，手填优先")}
          {field("impactYear", "IF 统计年份", false, "YYYY，与论文年份无关")}
          {field("impactSource", "IF 来源（选填）", true, "例如 JCR 或期刊官网链接")}
        </>}
        {p && onShelf(p) ? field("bookCollection", "书籍分类", false, "选择或输入书籍分类") : field("collection", "分类", false, "选择分类或输入多级路径")}
        <Folders books={p && onShelf(p)} />
        {field("tags", "标签", false, "用逗号分隔")}
        <label className="field full">
          摘要
          <textarea
            rows={3}
            name="abstract"
            value={values.abstract || ""}
            onChange={(e) => set({ ...values, abstract: e.target.value })}
          />
        </label>
      </div>
      <div className="foot row">
        <div className="grow error">{error}</div>
        <button type="button" onClick={() => pop(null)}>
          取消
        </button>
        <button className="primary" disabled={work || !!duplicate}>
          保存文献
        </button>
      </div>
    </form>
  );
}
type LocalRef = {
  doc: string;
  block: string;
  text: string;
  doi: string;
  pid: string | null;
};

function LocalReferences({ paper }: { paper: Paper }) {
  const { papers, pop, refresh, toast } = useDesk();
  const [items, setItems] = useState<LocalRef[]>([]);
  const [loading, setLoading] = useState("");
  const [err, error] = useState("");
  useEffect(() => {
    let live = true;
    api<LocalRef[]>(`papers/${paper.id}/references`)
      .then((items) => {
        if (live) setItems(items);
      })
      .catch((e) => {
        if (live) error(fail(e));
      });
    return () => {
      live = false;
    };
  }, [paper.id, papers]);
  const matched = items.flatMap((x) => (x.pid ? [x.pid] : []));
  async function addDoi(doi: string) {
    setLoading(doi);
    error("");
    try {
      const [result] = await api<Paper[]>("discover", { query: doi });
      if (!result || result.doi?.toLowerCase() !== doi)
        throw Error("未找到相同 DOI 的题录");
      await api("papers", { ...result, collection: paper.collection });
      await refresh();
      toast("参考文献已入库");
    } catch (e) {
      error(fail(e));
    } finally {
      setLoading("");
    }
  }
  if (!items.length) return err ? <p className="error">{err}</p> : null;
  return (
    <section className="stack">
      <div className="row space wrap">
        <div>
          <b>文中参考文献 · {items.length} 条</b>
          <p className="note">本地比对，已匹配 {matched.length} 篇</p>
        </div>
        {matched.length > 0 && (
          <button
            className="border"
            onClick={() => pop({ kind: "cite", ids: matched })}
          >
            引用已匹配文献
          </button>
        )}
      </div>
      <div className="localrefs scroll">
        {items.map((item) => (
          <div className="row found" key={item.doc + ":" + item.block}>
            <div className="grow">{item.text}</div>
            {item.pid ? (
              <button
                className="link"
                onClick={() => pop({ kind: "cite", ids: [item.pid!] })}
              >
                引用
              </button>
            ) : item.doi ? (
              <button
                className="border"
                title="向 Crossref 查询此 DOI 并添加题录"
                disabled={!!loading}
                onClick={() => addDoi(item.doi)}
              >
                {loading === item.doi ? "查询中…" : "查 DOI 入库"}
              </button>
            ) : (
              <small>未匹配</small>
            )}
          </div>
        ))}
      </div>
      {err && <p className="error">{err}</p>}
    </section>
  );
}

function Discover({ current, folder, project }: { current?: Paper; folder?: string; project?: string }) {
  const { refresh, papers, toast } = useDesk(),
    [q, set] = useState(""),
    [rows, list] = useState<Paper[]>([]),
    [err, error] = useState(""),
    [loading, busy] = useState(false),
    [searched, done] = useState(false),
    [adding, save] = useState("");
  async function search() {
    busy(true);
    error("");
    list([]);
    try {
      list(
        await api<Paper[]>(
          "discover",
          current ? { pid: current.id } : { query: q.trim() },
        ),
      );
      done(true);
    } catch (e) {
      error(fail(e));
    } finally {
      busy(false);
    }
  }
  async function add(p: Paper) {
    save(p.title);
    error("");
    try {
      await api("papers", {
        ...p,
        collection: current?.collection || folder || "",
        project,
      });
      await refresh();
      toast("已添加文献");
    } catch (e) {
      error(fail(e));
    } finally {
      save("");
    }
  }
  return (
    <div className="stack">
      {current && <LocalReferences paper={current} />}
      {current ? (
        <div className="box stack">
          <b>{current.title}</b>
          <p className="info">
            {current.doi
              ? "用 DOI 在 Crossref 查找参考文献，缺少引文记录时使用公开题名匹配相关论文。"
              : "将向 Crossref 发送上方题名，按主题查找论文。未发表稿件请确认题名可以公开。"}
          </p>
          <button disabled={loading} className="primary" onClick={search}>
            <Search />
            在线查找
          </button>
        </div>
      ) : (
        <form
          className="row"
          onSubmit={(e) => {
            e.preventDefault();
            search();
          }}
        >
          <input
            autoFocus
            className="grow"
            placeholder="粘贴 DOI、DOI 链接或搜索论文标题"
            value={q}
            onChange={(e) => set(e.target.value)}
          />
          <button className="primary" disabled={!q.trim() || loading}>
            <Search />
            检索
          </button>
        </form>
      )}
      {!current && (
        <small>
          在线查询 Crossref 公开题录；入库后可在详情中添加全文和 Supplement。
        </small>
      )}
      {loading ? (
        <Busy text="正在查找文献…" />
      ) : err ? (
        <p className="error">{err}</p>
      ) : searched && !rows.length ? (
        <p className="empty">未找到结果，试试英文标题或 DOI。</p>
      ) : null}
      {rows.map((x, i) => {
        const exists = papers.some(
          (p) =>
            (x.doi && p.doi.toLowerCase() === x.doi.toLowerCase()) ||
            p.title.toLowerCase() === x.title.toLowerCase(),
        );
        return (
          <div className="row found" key={i}>
            <div className="grow">
              <small>
                {[x.relation, pretty(x)].filter(Boolean).join(" · ")}
              </small>
              <h3>{x.title}</h3>
              <p className="truncate note">{x.authors}</p>
              {x.doi && (
                <a
                  className="note link"
                  target="_blank"
                  rel="noreferrer"
                  href={"https://doi.org/" + x.doi}
                >
                  {x.doi} ↗
                </a>
              )}
            </div>
            <button
              className="border"
              disabled={!!adding || exists}
              onClick={() => add(x)}
            >
              {exists ? (
                <>
                  <Check />
                  已入库
                </>
              ) : (
                <>
                  <Plus />
                  入库
                </>
              )}
            </button>
          </div>
        );
      })}
    </div>
  );
}
function Cite({ ids }: { ids: string[] }) {
  const { toast, prefs } = useDesk(),
    [format, set] = useState(prefs.style),
    [styles, list] = useState<Record<string, string>>({}),
    [preview, show] = useState<{ entries: string[]; inline: string[] }>(),
    [err, error] = useState(""),
    [work, busy] = useState(false),
    [file, choose] = useState<File>();
  useEffect(() => {
    api<Record<string, string>>("styles")
      .then((items) => {
        list(items);
        if (!items[format]) set(Object.keys(items)[0]);
      })
      .catch((e) => error(fail(e)));
  }, []);
  useEffect(() => {
    let live = true;
    show(undefined);
    error("");
    api<{ entries: string[]; inline: string[] }>("citations", {
      ids,
      style: format,
    })
      .then((r) => {
        if (live) {
          show(r);
        }
      })
      .catch((e) => {
        if (live) error(fail(e));
      });
    return () => {
      live = false;
    };
  }, [format]);
  async function copy(value: string) {
    try {
      await navigator.clipboard.writeText(value);
      toast("已复制到剪贴板");
    } catch {
      error("复制失败，请手动选择文本。");
    }
  }
  async function exportAs(fmt: string) {
    busy(true);
    try {
      if (fmt === "docx") {
        const data = new FormData();
        data.append("style", format);
        data.append("ids", ids.join(","));
        if (file) data.append("file", file);
        await download("word", data, "Pixnix-References.docx");
      } else await download("export/" + fmt, { ids }, "Pixnix." + fmt);
      toast("已生成文件");
    } catch (e) {
      error(fail(e));
    } finally {
      busy(false);
    }
  }
  return (
    <div className="stack">
      <div className="row space wrap">
        <label className="row">
          样式
          <select value={format} onChange={(e) => set(e.target.value)}>
            {Object.entries(styles).map(([id, label]) => (
              <option value={id} key={id}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <small>已选择 {ids.length} 篇</small>
      </div>
      {preview ? (
        <>
          <div className="refpreview scroll box">
            {preview.entries.map((r, i) => (
              <div className="refitem" key={ids[i]}>
                <p>{r}</p>
                <div className="row wrap">
                  <button
                    onClick={() => copy(preview.inline[i])}
                    title="复制文内引用"
                  >
                    <Copy />
                    {preview.inline[i] || "文内引用"}
                  </button>
                  <button
                    className="link"
                    onClick={() => copy("[[cite:" + ids[i] + "]]")}
                  >
                    <FileText />
                    复制 Word 占位符
                  </button>
                </div>
              </div>
            ))}
          </div>
          <div className="row wrap">
            <button
              className="primary"
              onClick={() => copy(preview.entries.join("\n"))}
            >
              <Copy />
              复制参考文献
            </button>
            <button className="border" onClick={() => exportAs("bib")}>
              BibTeX
            </button>
            <button className="border" onClick={() => exportAs("ris")}>
              RIS
            </button>
          </div>
        </>
      ) : !err ? (
        <Busy />
      ) : null}
      <div className="wordbox stack">
        <b>写入 Word</b>
        <p className="info">
          可直接生成参考文献表，或将上方占位符粘贴到 Word 正文，在文末放置{" "}
          <button className="tag" onClick={() => copy("[[bibliography]]")}>
            [[bibliography]] <Copy />
          </button>
          ，再选择该 .docx 文件。生成新副本，原文件保持不变。
        </p>
        <div className="row wrap">
          <label className="button border">
            <FileUp />
            {file ? "重新选择" : "选择已有 DOCX"}
            <input
              type="file"
              hidden
              accept=".docx"
              onChange={(e) => choose(e.target.files?.[0])}
            />
          </label>
          <span className="grow truncate">{file?.name}</span>
          {file && <button onClick={() => choose(undefined)}>移除</button>}
          <button
            className="primary"
            disabled={work || !preview}
            onClick={() => exportAs("docx")}
          >
            <Download />
            {file ? "生成引用副本" : "导出 DOCX"}
          </button>
        </div>
        <small>
          在 Word 内直接插入：
          <a href="/word/README.md" target="_blank">
            加载项安装说明 ↗
          </a>
        </small>
      </div>
      {err && <p className="error">{err}</p>}
    </div>
  );
}
