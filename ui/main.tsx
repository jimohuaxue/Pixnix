import { useState, useEffect, useRef } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource-variable/manrope";
import "@fontsource-variable/source-serif-4";
import "katex/dist/katex.min.css";
import "./base.css";
import {
  api,
  Desk,
  Busy,
  fail,
  type Config,
  type Preferences,
  type Paper,
  type Popup,
  type Project,
} from "./core";
import Reader from "./Reader";
import Library from "./Library";
import { LibraryChatProvider } from "./LibraryAI";
import type { SearchState, SearchHit } from "./FullSearch";
import type { Card } from "./Evidence";
import Dialogs from "./Dialogs";
import { takeCapture } from "./capture";

function App() {
  const [papers, list] = useState<Paper[]>([]),
    [folders, setFolders] = useState<string[]>([]),
    [projects, setProjects] = useState<Project[]>([]),
    [book, setBook] = useState<Paper | null>(null),
    [cfg, setCfg] = useState<Config>(null!),
    [prefs, setPrefs] = useState<Preferences>(null!),
    [msg, show] = useState(""),
    [modal, pop] = useState<Popup | null>(null),
    [loading, setLoading] = useState(true),
    [fatal, error] = useState("");
  // Keep query and excerpts out of browser history and persistent storage.
  const [search, setSearch] = useState<SearchState>();
  const [target, setTarget] = useState<SearchHit>();
  const timer = useRef(0),
    serial = useRef(0);
  function toast(message: string) {
    show(message);
    clearTimeout(timer.current);
    timer.current = window.setTimeout(() => show(""), 3600);
  }
  function read(id: string, doc?: string, hit?: SearchHit) {
    setTarget(hit);
    location.hash = "/read/" + id + (doc ? "/" + doc : "");
  }
  async function refresh() {
    const [rows, paths, groups] = await Promise.all([
      api<Paper[]>("papers"),
      api<string[]>("collections"),
      api<Project[]>("projects"),
    ]);
    setProjects(groups);
    setFolders(paths);
    list(rows);
    const id = location.hash.split("/")[2];
    if (id && rows.some((r) => r.id === id)) {
      const p = await api<Paper>("papers/" + id);
      setBook((prev) => (prev?.id === id ? p : prev));
    }
  }
  async function edit(p: Paper, changes: Partial<Paper>) {
    const next = await api<Paper>("papers/" + p.id, changes, "PATCH");
    list((ps) => ps.map((x) => (x.id === next.id ? next : x)));
    setBook((b) => (b?.id === next.id ? { ...b, ...next, docs: b.docs } : b));
  }
  async function load() {
    const version = ++serial.current;
    setLoading(true);
    pop(null);
    error("");
    let capture;
    try { capture = takeCapture(); }
    catch { toast("无法识别网页题录，请重新采集或手动录入。"); }
    try {
      const [rows, config, paths, preferences, groups] = await Promise.all([
        api<Paper[]>("papers"),
        api<Config>("settings"),
        api<string[]>("collections"),
        api<Preferences>("preferences"),
        api<Project[]>("projects"),
      ]);
      if (version !== serial.current) return;
      list(rows);
      setCfg(config);
      setPrefs(preferences);
      setFolders(paths);
      setProjects(groups);
      if (!location.hash) {
        const first = rows.find((p) => p.docs.some((d) => d.part === "main"));
        history.replaceState(
          null,
          "",
          first && preferences.startup === "recent"
            ? "#/read/" + first.id
            : "#/library",
        );
      }
      let [, route, requested, attachment] = location.hash.split("/");
      if (route === "evidence" || route === "evidence-source" || route === "research-source") {
        try {
          if (!/^[a-f0-9]{32}$/.test(requested)) throw Error("无效的证据链接");
          const card = await api<Card>(`${route}/${requested}`);
          if (version !== serial.current) return;
          const paper = rows.find(p => p.id === card.pid);
          if (!paper?.docs.some(d => d.id === card.doc)) throw Error("原附件已变化，请从证据库重新打开");
          route = "read";
          requested = card.pid;
          attachment = card.doc;
          setTarget({ pid: requested, doc: attachment, title: paper.title, block: card.block, offset: card.offset,
            kind: card.side === "zh" ? "zh" : "original", page: card.page, snippet: card.quote, region: card.region });
          history.replaceState(null, "", `#/read/${requested}/${attachment}`);
        } catch (e) {
          if (version !== serial.current) return;
          history.replaceState(null, "", "#/library");
          toast(fail(e));
        }
      }
      let id = requested;
      if (route === "read" && id && !rows.some((r) => r.id === id)) {
        const aliases = await api<{ source: string; target: string }[]>("merges");
        if (version !== serial.current) return;
        const match = aliases.find((item) => item.source === id);
        if (match) {
          id = match.target;
          history.replaceState(null, "", "#/read/" + id + (attachment ? "/" + attachment : ""));
        }
      }
      if (route === "read" && id && rows.some((p) => p.id === id)) {
        await api(`papers/${id}/open`, {});
        const p = await api<Paper>("papers/" + id);
        if (version !== serial.current) return;
        setBook(p);
        document.title = p.title + " · Pixnix";
      } else {
        setBook(null);
        if (capture) {
          setSearch(undefined);
          sessionStorage.setItem("pixnix-scope", "全部文献");
          pop({ kind: "meta", capture });
        }
        document.title = "文献库 · Pixnix";
      }
    } catch (e) {
      error(fail(e));
    } finally {
      if (version === serial.current) setLoading(false);
    }
  }
  useEffect(() => {
    // Startup may already have consumed the capture and cleaned its URL.
    // Do not let a stale navigation close the current review or reader.
    function navigate(event: HashChangeEvent) {
      if (event.newURL === location.href) void load();
    }
    load();
    window.addEventListener("hashchange", navigate);
    return () => window.removeEventListener("hashchange", navigate);
  }, []);
  if (fatal)
    return (
      <div className="center">
        <h2>没有连上本地文献库</h2>
        {fatal}
        <button className="primary" onClick={load}>
          重试
        </button>
      </div>
    );
  if (!cfg)
    return (
      <div className="center">
        <Busy text="打开文献库…" />
      </div>
    );
  return (
    <Desk.Provider
      value={{
        papers,
        folders,
        projects,
        cfg,
        setCfg,
        prefs,
        setPrefs,
        toast,
        refresh,
        edit,
        pop,
        read,
      }}
    >
      <LibraryChatProvider active={!loading}>
      {loading ? <div className="center"><Busy text="打开文献库…"/></div> : book ? (
        <Reader key={book.id} paper={book} change={setBook}
          target={target?.pid === book.id && target.doc === location.hash.split("/")[3] ? target : undefined} />
      ) : (
        <Library searchState={search} setSearch={setSearch} locate={hit => read(hit.pid, hit.doc, hit)} />
      )}
      {modal && <Dialogs key={modal.kind} modal={modal} />}
      </LibraryChatProvider>
      {msg && (
        <div role="status" className="toast" onClick={() => show("")}>
          {msg}
        </div>
      )}
    </Desk.Provider>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
