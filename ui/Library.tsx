import { useState, useEffect, useRef } from "react";
import {
  Plus,
  Sparkles,
  Book,
  Settings,
  Search,
  Star,
  LibraryBig,
  Clock3,
  FileText,
  BookOpen,
  BookmarkCheck,
  Highlighter,
  Tags,
  UploadCloud,
  ChevronRight,
  PanelLeft,
  Quote,
  Download,
  PenLine,
  Trash2,
  X,
  MoreHorizontal,
  NotebookPen,
  Network,
  BookMarked,
  FolderInput,
  Folders,
  Database,
  Inbox,
  FileQuestion,
  ListChecks,
  GitMerge,
  History,
  RefreshCw,
} from "lucide-react";
import { useDesk, api, fail, Logo, pretty, stamp, type Paper } from "./core";
import { Categories, TagEditor, Batch, inside } from "./Organize";
import { importFiles } from "./importFiles";
import "./library.css";
import Backups from "./Backups";
import MetadataDetails from "./MetadataDetails";
import { CoverThumb, Impact, JournalCard } from "./Journal";
import Editions from "./Editions";
import Split from "./Split";
import { JobButton, useJobs } from "./Jobs";
import LibraryActions, { type Action } from "./LibraryActions";
import LibraryAI from "./LibraryAI";
import { Enrich } from "./Intake";
import OpenAccess from "./OpenAccess";
import { ProjectList, ProjectMembers } from "./Projects";
import FullSearch, { type SearchHit, type SearchState } from "./FullSearch";

export default function Library({ searchState, setSearch, locate }: {
  searchState?: SearchState;
  setSearch: (state?: SearchState) => void;
  locate: (hit: SearchHit) => void;
}) {
  const queue = useJobs();
  const { papers, projects, read, pop, edit, refresh, toast, cfg, prefs } = useDesk(),
    [projectIds, setProjectIds] = useState<string[]>(),
    [organizing, setOrganizing] = useState(false),
    [focus, setFocus] = useState(""),
    [filter, select] = useState(
      () => sessionStorage.getItem("pixnix-scope") || "全部文献",
    ),
    [batch, setBatch] = useState<"tag" | "move">(),
    [backup, showBackup] = useState(false),
    [lookup, setLookup] = useState<Paper[]>(),
    [action, manage] = useState<Action | "enrich">(),
    [dragging, drag] = useState(false),
    [work, busy] = useState(""),
    [report, reportErrors] = useState(""),
    [q, query] = useState(""),
    [sort, order] = useState(prefs.sort),
    [checks, check] = useState<string[]>([]),
    [results, match] = useState<string[]>([]),
    [drawer, setDrawer] = useState<"nav" | "detail">(),
    search = useRef<HTMLInputElement>(null);
  const nav = drawer === "nav", side = drawer === "detail";
  const bookShelf = filter === "电子书";
  useEffect(() => order(prefs.sort), [prefs.sort]);
  const rules: Record<string, (p: Paper) => boolean> = {
    全部文献: () => true,
    最近阅读: (p) => !!p.opened,
    星标文献: (p) => p.favorite,
    未读: (p) => p.status === "未读",
    在读: (p) => p.status === "在读",
    已读: (p) => p.status === "已读",
    有批注: (p) => !!p.noteCount,
    缺少全文: needsFullText,
    题录待补: (p) => !isBook(p) && (!p.authors || !p.year || !p.journal || !p.doi),
  };
  const icons = [
    LibraryBig,
    Clock3,
    Star,
    FileText,
    BookOpen,
    BookmarkCheck,
    Highlighter,
    FileQuestion,
    ListChecks,
  ];
  const tags = [...new Set(papers.flatMap((x) => x.tags))];
  const scope = filter.startsWith("/") ? filter.slice(1) : "";
  const project = projects.find(p => filter === "@" + p.id);
  const memberIds = new Set(project?.ids);
  useEffect(() => {
    if (filter.startsWith("@") && !project) choose("全部文献");
  }, [project, filter]);
  function needsFullText(p: Paper) { return !p.docs.some(d => d.part === "main"); }
  function isBook(p: Paper) { return p.docs.some(d => d.part === "main" && /\.(epub|equb|mobi|cbz)$/i.test(d.filename)); }
  function apply(p: Paper) {
    if (bookShelf) return isBook(p);
    if (project) return memberIds.has(p.id);
    return scope
      ? inside(p.collection, scope)
      : filter.startsWith("#")
        ? p.tags.includes(filter.slice(1))
        : (rules[filter] || rules["全部文献"])(p);
  }
  const term = q.trim().toLowerCase();
  const matching = new Set(results);
  const rows = papers
    .filter(
      (p) =>
        apply(p) &&
        (!term ||
          matching.has(p.id) ||
          [
            p.title,
            p.authors,
            p.journal,
            p.citeKey, p.publisher, p.eprint,
            p.doi,
            p.url,
            p.published,
            p.year,
            p.abstract,
            p.tags.join(" "),
          ]
            .join(" ")
            .toLowerCase()
            .includes(term)),
    )
    .sort((a, b) =>
      sort === "标题"
        ? a.title.localeCompare(b.title)
        : sort === "添加时间"
          ? b.created - a.created
          : sort === "发表时间"
            ? (b.published || b.year).localeCompare(a.published || a.year)
            : b.opened - a.opened,
    );
  const [page, setPage] = useState(1);
  const pageSize = 100;
  const pages = Math.max(1, Math.ceil(rows.length / pageSize));
  const activePage = Math.min(page, pages);
  const pageRows = rows.slice((activePage - 1) * pageSize, activePage * pageSize);
  const current = pageRows.find((r) => r.id === focus) || pageRows[0];
  useEffect(() => setPage(1), [filter, sort, term]);
  useEffect(() => {
    if (page > pages) setPage(pages);
  }, [page, pages]);
  const visible = new Map(rows.map(p => [p.id,p]));
  const selected = checks.filter(id => visible.has(id));
  const selectedSet = new Set(selected);
  const picked = selected.map(id => visible.get(id)!);
  const missing = picked.filter(needsFullText);
  useEffect(() => {
    match([]);
    let live = true;
    const timer = setTimeout(() => {
      if (term)
        api<string[]>("find?q=" + encodeURIComponent(term))
          .then((x) => {
            if (live) match(x);
          })
          .catch((e) => toast(fail(e)));
    }, 180);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [term, papers]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (document.querySelector("dialog[open]")) return;
      if ((e.metaKey || e.ctrlKey) && e.key === "k") {
        e.preventDefault();
        search.current?.focus();
      }
      if (e.key === "Escape") {
        setDrawer(undefined);
        check([]);
        query("");
      }
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, []);
  function choose(next: string) {
    select(next);
    sessionStorage.setItem("pixnix-scope", next);
    query("");
    check([]);
    setDrawer(undefined);
  }
  function toggle(p: Paper) {
    check(
      selected.includes(p.id)
        ? selected.filter((k) => k !== p.id)
        : [...selected, p.id],
    );
  }
  function open(p: Paper) {
    if (!p.docs.length) {
      setFocus(p.id);
      setDrawer("detail");
    } else read(p.id);
  }
  async function remove() {
    if (
      !confirm(
        `将《${current.title}》移至回收站？附件、笔记、译文和对话会保留，可随时恢复。`,
      )
    )
      return;
    try {
      await api("papers/" + current.id, undefined, "DELETE");
      await refresh();
      setDrawer(undefined);
      toast("已移至回收站，可从左栏恢复");
    } catch (e) {
      toast(fail(e));
    }
  }
  function patch(p: Paper, changes: Partial<Paper>) {
    edit(p, changes).catch((e) => toast(fail(e)));
  }
  async function drop(files: File[], target = scope) {
    drag(false);
    if (!files.length || work) return;
    reportErrors("");
    const destination = target ? undefined : project?.id;
    const tag = !target && filter.startsWith("#") ? filter.slice(1) : "";
    const pdfs = files.filter(f => /\.pdf$/i.test(f.name));
    const other = files.filter(f => !/\.pdf$/i.test(f.name));
    const inbox = () => pop({ kind: "intake", files: pdfs, collection: target, project: destination, tags: tag ? [tag] : [] });
    if (!other.length) return inbox();
    try {
      const r = await importFiles(
        other,
        target,
        busy,
        undefined,
        tag ? [tag] : [],
        destination,
      );
      await refresh();
      if (r.count) {
        const shelf = bookShelf && other.every(f => /\.(epub|equb|mobi|cbz)$/i.test(f.name)) ? filter : "全部文献";
        choose(destination ? "@" + destination : target ? "/" + target : tag ? "#" + tag : shelf);
        setFocus(r.last);
      }
      if (r.failures.length) reportErrors([r.info, ...r.failures].join("\n"));
      else toast(r.info);
      if (r.suggestions.length) {
        pop({ kind: "suggestions", suggestions: r.suggestions, files: pdfs, collection: target, project: destination, tags: tag ? [tag] : [] });
      } else if (pdfs.length) inbox();
    } catch (e) {
      reportErrors(fail(e));
    } finally {
      busy("");
    }
  }
  const add = () => pop({ kind: "add", collection: scope, project: project?.id });
  const expand = () => setSearch({ q: q.trim(), kind: "all", offset: 0 });
  function openHit(hit: SearchHit, paper: Paper) {
    if (hit.doc) return locate(hit);
    setSearch(undefined);
    if (hit.kind === "notebook") return pop({ kind: "notebook", paper });
    choose("全部文献");
    setFocus(paper.id);
    query(paper.title);
    setDrawer("detail");
  }
  return (
    <div
      className={"app library " + (nav ? "shown" : "")}
      onDragOver={(e) => {
        if (e.dataTransfer.types.includes("Files")) {
          e.preventDefault();
          drag(!(e.target as Element).closest(".treeLine"));
        }
      }}
      onDragLeave={(e) => {
        if (
          !e.relatedTarget ||
          !e.currentTarget.contains(e.relatedTarget as Node)
        )
          drag(false);
      }}
      onDrop={(e) => {
        e.preventDefault();
        if (!(e.target as Element).closest("dialog"))
          drop(Array.from(e.dataTransfer.files));
        else drag(false);
      }}
    >
      {searchState && <FullSearch state={searchState} set={setSearch} open={openHit} close={() => setSearch(undefined)} />}
      {projectIds && <ProjectMembers ids={projectIds} current={project} close={changed => {
        setProjectIds(undefined);
        if (changed) check([]);
      }}/>}
      {lookup && <OpenAccess papers={lookup} close={() => setLookup(undefined)} />}
      {backup && <Backups close={() => showBackup(false)} />}
      {organizing && <LibraryAI rows={rows} picked={picked} close={() => setOrganizing(false)} />}
      {action === "enrich" ? (
        <Enrich papers={picked} close={() => manage(undefined)} finish={() => {
          manage(undefined); check([]); refresh().catch(e => toast(fail(e)));
        }} />
      ) : action && (
        <LibraryActions mode={action} selected={picked} close={() => manage(undefined)} />
      )}
      {batch && (
        <Batch
          ids={selected}
          mode={batch}
          scope={scope}
          finish={(f) => {
            setBatch(undefined);
            if (f) choose(f);
            else if (f === "") check([]);
          }}
        />
      )}
      <header className="row appbar">
        <button className="mobile" title="打开导航" aria-expanded={nav} onClick={() => setDrawer(nav ? undefined : "nav")}>
          <PanelLeft />
        </button>
        <Logo />
        <span className="sep desk" />
        <div className="row libsearch">
          <Search />
          <input
            ref={search}
            placeholder="搜索标题、作者、DOI 或全文"
            maxLength={256}
            onKeyDown={e => {
              if (e.key === "Enter" && !e.nativeEvent.isComposing) expand();
            }}
            value={q}
            onChange={(e) => query(e.target.value)}
          />
          {q ? (
            <button onClick={() => query("")}>
              <X />
            </button>
          ) : (
            <kbd className="desk">Ctrl K</kbd>
          )}
          <button className="searchExpand" title="全库检索 · Enter" onClick={expand}>全库</button>
        </div>
        <div className="grow" />
        <JobButton queue={queue} />
        <button title="设置" onClick={() => pop({ kind: "preferences" })}>
          <Settings />
        </button>
        <button onClick={add} title="添加文献" className="primary">
          <Plus />
          <span className="notphone">添加文献</span>
        </button>
      </header>
      <div className="main">
        {nav && <div className="scrim" onClick={() => setDrawer(undefined)} />}
        <aside className="side">
          <div className="scroll grow filters">
            <button className="intakeLink" onClick={() => pop({kind:"intake",collection:scope,project:project?.id,
              tags:filter.startsWith("#") ? [filter.slice(1)] : []})}>
              <Inbox/>智能收件箱
            </button>
            <button onClick={() => {setDrawer(undefined); pop({ kind: "evidence" });}}>
              <BookMarked/>科研证据库
            </button>
            <button onClick={() => {setDrawer(undefined); pop({kind:"atlas", project:project?.id});}}>
              <Network/>论文地图
            </button>
            <button onClick={() => {setDrawer(undefined); pop({kind:"research", project:project?.id});}}>
              <NotebookPen/>研究工作台
            </button>
            <button className={bookShelf ? "active" : ""} onClick={() => choose("电子书")}>
              <Book/>电子书<small>{papers.filter(isBook).length}</small>
            </button>
            {Object.keys(rules).map((x, i) => {
              const Icon = icons[i];
              return (
                <div key={x}>
                  {i === 3 && <h4>阅读状态</h4>}
                  {i === 7 && <h4>整理文献</h4>}
                  <button
                    onClick={() => choose(x)}
                    className={x === filter ? "active" : ""}
                  >
                    <Icon />
                    {x}
                    <small>{papers.filter(rules[x]).length}</small>
                  </button>
                </div>
              );
            })}
            <button onClick={() => manage("duplicates")}><GitMerge/>疑似重复</button>
            <button onClick={() => manage("history")}><History/>整理记录</button>
            <button onClick={() => manage("trash")}><Trash2/>回收站</button>
            <ProjectList current={project} choose={choose}/>
            <Categories scope={scope} choose={choose} onDropFiles={drop} />
            {!!tags.length && (
              <>
                <h4>标签</h4>
                <div className="row wrap tight">
                  {tags.map((t) => (
                    <button
                      key={t}
                      onClick={() => choose("#" + t)}
                      className={"tag " + (filter === "#" + t ? "active" : "")}
                    >
                      # {t}
                    </button>
                  ))}
                </div>
              </>
            )}
          </div>
          <div className="libfoot">
            <button title="配置模型" onClick={() => pop({ kind: "settings" })}>
              <i className="dot" />
              <span className="truncate">{cfg.active}</span>
              <ChevronRight />
            </button>
            <button onClick={() => showBackup(true)}>
              <Database />
              备份文献库
              <Download className="small" />
            </button>
          </div>
        </aside>
        <Split name="categories" />
        <section className="shelf grow">
          <div className="row space libtitle">
            <div className="row grow">
              <h1 className="truncate">{project?.name || scope || filter}</h1>
              <small>{rows.length} {bookShelf ? "本" : "篇"}</small>
            </div>
            <button className="aiLaunch" onClick={() => setOrganizing(true)}><Sparkles/>AI 管理</button>
            <select
              aria-label="排序"
              value={sort}
              onChange={(e) => order(e.target.value)}
            >
              {["最近打开", "添加时间", "发表时间", "标题"].map((v) => (
                <option key={v}>{v}</option>
              ))}
            </select>
          </div>
          <div className="dropHint row">
            <UploadCloud />
            {work ||
              (project ? "拖入文件加入本项目，PDF 需预览确认。也可在全部文献中勾选后点「管理项目」。" :
                filter === "缺少全文" ? "勾选文献查找开放全文，或拖入本地 PDF 匹配题录。" :
                filter === "题录待补" ? "缺作者、年份、出版物或 DOI。勾选有 DOI 的文献，可批量预览补全。" :
                bookShelf ? "拖入 EPUB、MOBI 小说或 CBZ 漫画，点击书名开始阅读。" :
                `拖入 PDF 先匹配，其他文件直接添加到${scope || (filter.startsWith("#") ? filter : "文献库")}`)}
          </div>
          {report && (
            <div className="importReport row">
              <span className="grow scroll error">{report}</span>
              <button title="关闭提示" onClick={() => reportErrors("")}>
                <X />
              </button>
            </div>
          )}
          <div className="listing">
            {dragging && (
              <div className="dropOverlay">
                <UploadCloud />
                松开添加到「
                {project?.name || scope || (filter.startsWith("#") ? filter : "文献库")}」
              </div>
            )}
            <div className="row tablehead">
              <input
                type="checkbox"
                aria-label="全选"
                title="选择所有符合当前筛选条件的文献（含其他页）"
                checked={!!rows.length && selected.length === rows.length}
                onChange={() =>
                  check(
                    selected.length === rows.length
                      ? []
                      : rows.map((p) => p.id),
                  )
                }
              />
              {selected.length ? (
                <>
                  <b className="grow">已选 {selected.length} 篇</b>
                  <button onClick={() => pop({kind:"research", ids:selected})}><NotebookPen/>联合研究</button>
                  <button onClick={() => pop({kind:"evidence", ids:selected, compare:true})}><BookMarked/>参数对比</button>
                  <button onClick={() => setProjectIds(selected)}><Folders/>管理项目</button>
                  {missing.length > 0 && <button onClick={() => setLookup(missing)}>
                    <Search/>查找全文
                  </button>}
                  <button disabled={!picked.some(p=>p.doi)} onClick={() => manage("enrich")}>
                    <RefreshCw/>补全题录
                  </button>
                  {selected.length === 2 && <button onClick={() => manage("compare")}><GitMerge/>对比合并</button>}
                  <button onClick={() => setBatch("tag")}>
                    <Tags />
                    打标签
                  </button>
                  <button onClick={() => setBatch("move")}>
                    <FolderInput />
                    移动
                  </button>
                  <button
                    className="link"
                    onClick={() => pop({ kind: "cite", ids: selected })}
                  >
                    <Quote />
                    引用与导出
                  </button>
                </>
              ) : (
                <>
                  <span className="grow">文献信息</span>
                  <span className="datecol">年份</span>
                  <span className="statuscol">状态</span>
                  <span className="iconcol">操作</span>
                </>
              )}
            </div>
            <div className="scroll grow" key={JSON.stringify([filter, sort, term, activePage])}>
              {pageRows.map((p) => (
                <div
                  className={
                    "row entry " + (p.id === current.id ? "picked" : "")
                  }
                  key={p.id}
                  onClick={() => setFocus(p.id)}
                >
                  <input
                    type="checkbox"
                    aria-label={"选择 " + p.title}
                    checked={selectedSet.has(p.id)}
                    onChange={() => toggle(p)}
                  />
                  <CoverThumb paper={p}/>
                  <div className="grow">
                    <button className="papername" onClick={() => open(p)}>
                      {p.title}
                    </button>
                    <div className="byline truncate" title={p.authors}>
                      {p.authors.split(";").slice(0, 3).join(", ")}
                      {p.authors.split(";").length > 3 ? " et al." : ""}
                      {p.authors && p.journal ? "  ·  " : ""}
                      {p.journal}
                    </div>
                    <div className="row badges">
                      <Impact paper={p}/>
                      {!p.docs.some(d => d.part === "main") && <span className="needsFile">{p.docs.length ? "缺正文" : "仅题录"}</span>}
                      {p.docs
                        .filter((d) => d.filename && d.part === "main")
                        .map((d) => (
                          <span key={d.id} className="filetag">
                            <FileText />
                            {d.part === "supp"
                              ? "SUPP"
                              : d.filename.split(".").pop()?.toUpperCase()}
                          </span>
                        ))}
                      {p.docs.some(d => d.part === "version") && <small>{p.docs.filter(d=>d.part === "version").length + 1} 版</small>}
                      {p.docs.some(d => d.part === "supp") && <small>SUPP × {p.docs.filter(d=>d.part === "supp").length}</small>}
                      {p.tags.slice(0, 2).map((t) => (
                        <span key={t} className="tag">
                          {t}
                        </span>
                      ))}
                      {p.noteCount > 0 && <small>{p.noteCount} 条批注</small>}
                    </div>
                  </div>
                  <span className="datecol">{p.year || "—"}</span>
                  <span className="statuscol">
                    <span
                      className={
                        "tag " +
                        (p.status === "已读"
                          ? "green"
                          : p.status === "未读"
                            ? "grey"
                            : "")
                      }
                    >
                      {p.status}
                    </span>
                  </span>
                  <div className="row tight iconcol">
                    <button
                      title="星标"
                      onClick={() => patch(p, { favorite: !p.favorite })}
                    >
                      <Star className={p.favorite ? "starred" : ""} />
                    </button>
                    <button
                      title="文献详情"
                      onClick={() => {
                        setFocus(p.id);
                        setDrawer("detail");
                      }}
                    >
                      <MoreHorizontal />
                    </button>
                  </div>
                </div>
              ))}
              {!rows.length && (
                <div className="empty shelfempty">
                  <LibraryBig className="hero" />
                  <h3>
                    {bookShelf && !term ? "书架还是空的" : papers.length ? "没有匹配的文献" : "从第一篇论文开始"}
                  </h3>
                  <p>
                    {bookShelf && !term ? "导入本地小说或漫画，离线阅读无需配置 AI。" : papers.length
                      ? "试试调整搜索词或筛选条件。"
                      : "导入 PDF、电子书、BibTeX 或 RIS，或输入 DOI 检索出版信息。"}
                  </p>
                  {bookShelf && !term ? <button className="primary" onClick={add}><Plus/>导入电子书</button> : papers.length ? (
                    <button
                      className="border"
                      onClick={() => choose("全部文献")}
                    >
                      清除筛选
                    </button>
                  ) : (
                    <button className="primary" onClick={add}>
                      <Plus />
                      添加文献
                    </button>
                  )}
                </div>
              )}
            </div>
            {pages > 1 && <nav className="row libraryPages" aria-label="文献分页">
              <small className="grow">{(activePage - 1) * pageSize + 1}–{Math.min(activePage * pageSize, rows.length)} / {rows.length} {bookShelf ? "本" : "篇"}</small>
              <button aria-label="上一页文献" disabled={activePage === 1} onClick={() => setPage(activePage - 1)}>上一页</button>
              <small aria-live="polite">{activePage} / {pages}</small>
              <button aria-label="下一页文献" disabled={activePage === pages} onClick={() => setPage(activePage + 1)}>下一页</button>
            </nav>}
          </div>
        </section>
        {current && (
          <>
            {side && (
              <div
                className="scrim detailmask"
                onClick={() => setDrawer(undefined)}
              />
            )}
            <Split name="detail" />
            <aside className={"detail scroll " + (side ? "inspect" : "")}>
              <div className="row space">
                <h3>文献详情</h3>
                <div className="row tight">
                  <button
                    title="编辑题录"
                    onClick={() => pop({ kind: "meta", paper: current })}
                  >
                    <PenLine />
                  </button>
                  <button
                    className="closeDetail"
                    title="关闭详情"
                    onClick={() => setDrawer(undefined)}
                  >
                    <X />
                  </button>
                </div>
              </div>
              <div className="meta">
                <JournalCard paper={current} fallback={<small>{pretty(current) || "本地文献"}</small>}/>
                <h2>{current.title}</h2>
              </div>
              <div className="row tight">
                <button
                  className="primary grow"
                  onClick={() =>
                    current.docs.length
                      ? read(current.id)
                      : pop({ kind: "attach", part: "main", paper: current })
                  }
                >
                  <BookOpen />
                  {current.docs.some((d) => d.part === "main")
                    ? "打开阅读器"
                    : current.docs.length
                      ? "阅读摘要"
                      : "添加原文"}
                </button>
                <button
                  className="border"
                  onClick={() => pop({ kind: "cite", ids: [current.id] })}
                >
                  <Quote />
                  引用
                </button>
              </div>
              {needsFullText(current) && <button className="attachment" onClick={() => setLookup([current])}>
                <Search/> 查找全文
              </button>}
              <button
                className="attachment"
                onClick={() => pop({ kind: "notebook", paper: current })}
              >
                <NotebookPen /> Typst 笔记
              </button>
              <div className="fields">
                <div>
                  阅读状态
                  <select
                    value={current.status}
                    onChange={(e) => patch(current, { status: e.target.value })}
                  >
                    {["未读", "在读", "已读"].map((v) => (
                      <option key={v}>{v}</option>
                    ))}
                  </select>
                </div>
                <div>
                  分类<b>{current.collection || "未分类"}</b>
                </div>
                <div>
                  上次阅读
                  <b>{current.opened ? stamp(current.opened) : "尚未打开"}</b>
                </div>
              </div>
              <section className="projectLinks">
                <button className="attachment" onClick={() => setProjectIds([current.id])}><Folders/>管理项目</button>
                <div className="row wrap tight">
                  {projects.filter(g => g.ids.includes(current.id)).map(g =>
                    <button key={g.id} className="tag truncate" onClick={() => choose("@" + g.id)}>{g.name}</button>)}
                </div>
              </section>
              <TagEditor paper={current} key={current.id} />
              <MetadataDetails paper={current} />
              <Editions key={"editions:" + current.id} paper={current}/>
              <button
                className="link related"
                onClick={() => pop({ kind: "related", paper: current })}
              >
                <Search />
                查找相关文献
              </button>
              {current.abstract && (
                <details>
                  <summary>摘要</summary>
                  <p className="info">{current.abstract}</p>
                </details>
              )}
              <button className="danger del" onClick={remove}>
                <Trash2 />
                移至回收站
              </button>
            </aside>
          </>
        )}
      </div>
    </div>
  );
}
