import { useState, useEffect, useRef } from "react";
import {
  Plus,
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
import { useDesk, api, bookFile, fail, Logo, Modal, onShelf, pretty, stamp, type Paper } from "./core";
import { BookFilters, BookGrid, BookMove } from "./BookShelf";
import { Categories, TagEditor, Batch, inside } from "./Organize";
import PaperMenu, { type RowAction } from "./PaperMenu";
import { importFiles } from "./importFiles";
import "./library.css";
import Backups from "./Backups";
import MetadataDetails from "./MetadataDetails";
import { CoverThumb, Impact, JournalCard } from "./Journal";
import Editions from "./Editions";
import Split from "./Split";
import { JobButton, useJobs } from "./Jobs";
import LibraryActions, { type Action } from "./LibraryActions";
import { LibraryChatButton } from "./LibraryAI";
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
    [rowAction, setRowAction] = useState<{ id: string; action: RowAction }>(),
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
    search = useRef<HTMLInputElement>(null),
    detail = useRef<HTMLElement>(null);
  const target = rowAction && papers.find(p => p.id === rowAction.id);
  const nav = drawer === "nav", side = drawer === "detail";
  const bookShelf = filter === "电子书" || filter.startsWith("books:");
  const bookFolder = filter.startsWith("books:/") ? filter.slice(7) : undefined;
  const bookHeading = bookFolder !== undefined ? bookFolder || "未分类" :
    filter === "books:reading" ? "正在读" : filter === "books:stars" ? "收藏的书" : "电子书架";
  const books = papers.filter(onShelf);
  const articles = papers.filter(p => !onShelf(p));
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
    题录待补: (p: Paper) => !p.authors || !p.year || !p.journal || !p.doi,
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
  const tags = [...new Set(articles.flatMap((x) => x.tags))];
  const scope = filter.startsWith("/") ? filter.slice(1) : "";
  const project = projects.find(p => filter === "@" + p.id);
  const memberIds = new Set(project?.ids);
  useEffect(() => {
    if (filter.startsWith("@") && !project) choose("全部文献");
  }, [project, filter]);
  function needsFullText(p: Paper) { return !p.docs.some(d => d.part === "main"); }
  function apply(p: Paper) {
    if (bookShelf) return bookFolder !== undefined ? (p.bookCollection || "") === bookFolder :
      filter === "books:reading" ? p.status === "在读" : filter === "books:stars" ? p.favorite : true;
    if (project) return memberIds.has(p.id);
    return scope
      ? inside(p.collection, scope)
      : filter.startsWith("#")
        ? p.tags.includes(filter.slice(1))
        : (rules[filter] || rules["全部文献"])(p);
  }
  const term = q.trim().toLowerCase();
  const matching = new Set(results);
  const rows = (bookShelf ? books : project ? papers : articles)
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
            bookShelf ? p.bookCollection : "",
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
  const pickedBooks = picked.filter(onShelf);
  const mixed = pickedBooks.length > 0 && pickedBooks.length < picked.length;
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
    reportErrors("");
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
  function inspect(p: Paper) {
    setFocus(p.id);
    setDrawer("detail");
    if (detail.current) detail.current.scrollTop = 0;
  }
  function open(p: Paper) {
    if (!p.docs.length) inspect(p);
    else read(p.id);
  }
  async function remove(paper: Paper) {
    if (
      !confirm(
        `将《${paper.title}》移至回收站？附件、笔记、译文和对话会保留，可随时恢复。`,
      )
    )
      return;
    try {
      await api("papers/" + paper.id, undefined, "DELETE");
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
    if (bookShelf && files.some(f => !bookFile(f.name))) {
      reportErrors("书架仅导入 EPUB、MOBI 和 CBZ，请在全部文献中添加其他文件。");
      return;
    }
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
        bookFolder,
      );
      await refresh();
      if (r.count) {
        const onlyBooks = other.every(f => bookFile(f.name));
        choose(destination ? "@" + destination : onlyBooks ? (bookFolder ? filter : "电子书") :
          target ? "/" + target : tag ? "#" + tag : "全部文献");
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
  const add = () => pop({ kind: "add", collection: scope, project: project?.id,
    bookCollection: bookShelf ? bookFolder || "" : undefined, booksAdded: () => choose("电子书") });
  const expand = () => setSearch({ q: q.trim(), kind: "all", offset: 0 });
  function openHit(hit: SearchHit, paper: Paper) {
    if (hit.doc) return locate(hit);
    setSearch(undefined);
    if (hit.kind === "notebook") return pop({ kind: "notebook", paper });
    choose(onShelf(paper) ? "电子书" : "全部文献");
    setFocus(paper.id);
    query(paper.title);
    setDrawer("detail");
  }
  return (
    <div
      className={"app library " + (nav ? "shown " : "") + (bookShelf ? "bookshelf" : "")}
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
      {target && rowAction?.action === "move" && (onShelf(target) ?
        <BookMove items={[target]} close={folder => {
          setRowAction(undefined);
          if (folder !== undefined && bookShelf) choose("books:/" + folder);
        }}/> :
        <Batch ids={[target.id]} mode="move" scope={target.collection} finish={() => setRowAction(undefined)} />
      )}
      {target && rowAction?.action === "tags" && (
        <Modal title="管理标签" close={() => setRowAction(undefined)}>
          <p className="info">{target.title}</p>
          <TagEditor paper={target} />
        </Modal>
      )}
      {target && rowAction?.action === "projects" && (
        <ProjectMembers ids={[target.id]} current={project} close={() => setRowAction(undefined)} />
      )}
      {projectIds && <ProjectMembers ids={projectIds} current={project} close={changed => {
        setProjectIds(undefined);
        if (changed) check([]);
      }}/>}
      {lookup && <OpenAccess papers={lookup} close={() => setLookup(undefined)} />}
      {backup && <Backups close={() => showBackup(false)} />}
      {action === "enrich" ? (
        <Enrich papers={picked} close={() => manage(undefined)} finish={() => {
          manage(undefined); check([]); refresh().catch(e => toast(fail(e)));
        }} />
      ) : action && (
        <LibraryActions mode={action} selected={picked} close={() => manage(undefined)} />
      )}
      {batch && (batch === "move" && pickedBooks.length ? <BookMove items={pickedBooks} close={folder => {
        setBatch(undefined);
        if (folder !== undefined && bookShelf) choose("books:/"+folder);
        else if (folder !== undefined) check([]);
      }}/> :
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
            placeholder={bookShelf ? "搜索书架" : "搜索标题、作者、DOI 或全文"}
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
        <LibraryChatButton rows={bookShelf ? undefined : rows} picked={bookShelf ? undefined : picked}/>
        <button title="设置" onClick={() => pop({ kind: "preferences" })}>
          <Settings />
        </button>
        <button onClick={add} title={bookShelf ? "添加电子书" : "添加文献"} className="primary">
          <Plus />
          <span className="notphone">{bookShelf ? "添加电子书" : "添加文献"}</span>
        </button>
      </header>
      <div className="main">
        {nav && <div className="scrim" onClick={() => setDrawer(undefined)} />}
        <aside className="side">
          <div className="scroll grow filters">
            {!bookShelf && <button onClick={() => choose("电子书")}>
              <Book/>电子书<small>{books.length}</small>
            </button>}
            {bookShelf ? <>
              <button onClick={() => choose("全部文献")}><LibraryBig/>全部文献<small>{articles.length}</small></button>
              <BookFilters books={books} active={filter} choose={choose}/>
              <button onClick={() => manage("trash")}><Trash2/>回收站</button>
            </> : <>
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
                    <small>{articles.filter(rules[x]).length}</small>
                  </button>
                </div>
              );
            })}
            <button onClick={() => manage("duplicates")}><GitMerge/>疑似重复</button>
            <button onClick={() => manage("history")}><History/>整理记录</button>
            <button onClick={() => manage("trash")}><Trash2/>回收站</button>
            <ProjectList current={project} choose={choose}/>
            <Categories scope={scope} choose={choose} onDropFiles={drop} papers={articles} />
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
            </>}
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
              <h1 className="truncate">{bookShelf ? bookHeading : project?.name || scope || filter}</h1>
              <small>{rows.length} {bookShelf ? "本" : "篇"}</small>
            </div>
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
                bookShelf ? "拖入 EPUB、MOBI 小说或 CBZ 漫画，点击封面开始阅读。" :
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
                {bookShelf ? bookHeading : project?.name || scope || (filter.startsWith("#") ? filter : "文献库")}」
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
              {bookShelf ? <>
                <span className="grow">{selected.length ? `已选 ${selected.length} 本` : "全选"}</span>
                {!!selected.length && <button onClick={() => setBatch("move")}><FolderInput/>移动到分类</button>}
              </> : selected.length ? (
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
                  <button disabled={mixed} title={mixed ? "请将文献和电子书分开移动" : undefined} onClick={() => setBatch("move")}>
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
            {bookShelf && pageRows.length ? <BookGrid key={JSON.stringify([filter, sort, term, activePage])}
              books={pageRows} checked={selectedSet} toggle={toggle} remove={remove} details={inspect}
              organize={(p, action) => setRowAction({id:p.id, action})} /> :
            <div className="scroll grow" key={JSON.stringify([filter, sort, term, activePage])}>
              {pageRows.map((p) => (
                <div
                  className={
                    "row entry " + (p.id === current.id ? "picked" : "")
                  }
                  key={p.id}
                  onClick={e => {
                    if (!(e.target as Element).closest("button, input, a")) inspect(p);
                  }}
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
                    <PaperMenu paper={p} remove={() => remove(p)}
                      organize={action => setRowAction({ id: p.id, action })}
                      details={() => {
                        inspect(p);
                        requestAnimationFrame(() => detail.current?.focus());
                      }}
                    />
                  </div>
                </div>
              ))}
              {!rows.length && (
                <div className="empty shelfempty">
                  <LibraryBig className="hero" />
                  <h3>
                    {bookShelf ? books.length ? "没有匹配的书籍" : "书架还是空的" : articles.length ? "没有匹配的文献" : "从第一篇论文开始"}
                  </h3>
                  <p>
                    {bookShelf && !books.length ? "导入本地小说或漫画，离线阅读无需配置 AI。" : (bookShelf ? books.length : articles.length)
                      ? "试试调整搜索词或筛选条件。"
                      : "导入 PDF、电子书、BibTeX 或 RIS，或输入 DOI 检索出版信息。"}
                  </p>
                  {bookShelf && !books.length ? <button className="primary" onClick={add}><Plus/>导入电子书</button> : (bookShelf || articles.length) ? (
                    <button
                      className="border"
                      onClick={() => choose(bookShelf ? "电子书" : "全部文献")}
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
            </div>}
            {pages > 1 && <nav className="row libraryPages" aria-label="文献分页">
              <small className="grow">{(activePage - 1) * pageSize + 1}–{Math.min(activePage * pageSize, rows.length)} / {rows.length} {bookShelf ? "本" : "篇"}</small>
              <button aria-label="上一页文献" disabled={activePage === 1} onClick={() => setPage(activePage - 1)}>上一页</button>
              <small aria-live="polite">{activePage} / {pages}</small>
              <button aria-label="下一页文献" disabled={activePage === pages} onClick={() => setPage(activePage + 1)}>下一页</button>
            </nav>}
          </div>
        </section>
        {current && (!bookShelf || side) && (
          <>
            {side && (
              <div
                className="scrim detailmask"
                onClick={() => setDrawer(undefined)}
              />
            )}
            {!bookShelf && <Split name="detail" />}
            <aside ref={detail} tabIndex={-1} aria-label="文献详情" className={"detail scroll " + (side ? "inspect" : "")}>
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
                  分类<b>{(onShelf(current) ? current.bookCollection : current.collection) || "未分类"}</b>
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
              <button className="danger del" onClick={() => remove(current)}>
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
