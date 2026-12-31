import { useEffect, useRef, useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  Download,
  Play,
  Save,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { api, Busy, fail, request, save, type Paper } from "./core";
import "./notebook.css";
import Split from "./Split";

type Revision = { source: string; version: number };
type Preview = { source: string; page: number; pages: number; url: string };
const memory = new Map<string, Revision>();
const storageWarning =
  "无法在浏览器中保留草稿。请保存到文献库或下载 .typ 后再离开。";
const template = `#set page(margin: 2cm)
#set text(lang: "zh", font: ("Libertinus Serif", "Noto Serif CJK SC"))

= 阅读笔记

== 核心观点

-

== 方法与证据


== 待验证的问题

`;

export default function Notebook({ paper }: { paper: Paper }) {
  const path = `papers/${encodeURIComponent(paper.id)}/notebook`;
  const key = `pixnix:typst:${paper.id}`;
  const [base, setBase] = useState<Revision>();
  const [source, setSource] = useState("");
  const [conflict, setConflict] = useState<Revision>();
  const [saving, setSaving] = useState(false);
  const [rendering, setRendering] = useState<"preview" | "pdf" | null>(null);
  const [preview, setPreview] = useState<Preview>();
  const [zoom, setZoom] = useState(false);
  const [error, setError] = useState("");
  const [warning, setWarning] = useState("");
  const [retry, setRetry] = useState(0);
  const [restored, setRestored] = useState(false);
  const alive = useRef(false);
  const editor = useRef<HTMLTextAreaElement>(null);
  const ownedDraft = useRef<string | null>(null);
  const file =
    (paper.title.replace(/[\\/:*?"<>|]/g, "_").slice(0, 60) || "笔记") +
    " - 笔记";
  const dirty = !!base && (base.source !== source || !!conflict);
  const stale = preview && preview.source !== source;

  // Keep a tab's edits separate while also allowing recovery after a browser restart.
  function draft(value?: Revision) {
    const previous = ownedDraft.current;
    const raw = value ? JSON.stringify(value) : null;
    ownedDraft.current = raw;
    if (value) memory.set(key, value);
    else memory.delete(key);
    try {
      for (const store of [sessionStorage, localStorage]) {
        if (raw !== null) store.setItem(key, raw);
        else if (store.getItem(key) === previous) store.removeItem(key);
      }
      memory.delete(key);
      setWarning("");
    } catch {
      setWarning(storageWarning);
    }
  }

  useEffect(() => {
    let active = true;
    alive.current = true;
    setError("");
    api<Revision>(path)
      .then((current) => {
        if (!active) return;
        let local = memory.get(key);
        try {
          const raw = sessionStorage.getItem(key) ?? localStorage.getItem(key);
          if (!local && raw !== null) {
            const parsed = JSON.parse(raw);
            if (
              typeof parsed?.source !== "string" ||
              !Number.isSafeInteger(parsed.version)
            )
              throw Error();
            local = parsed;
            ownedDraft.current = raw;
          }
        } catch {
          setWarning(storageWarning);
        }
        setBase(current);
        setSource(local?.source ?? current.source);
        if (local && local.source !== current.source) {
          setRestored(true);
          if (local.version !== current.version) setConflict(current);
        } else if (local) draft();
      })
      .catch((e) => {
        if (active) setError(fail(e));
      });
    return () => {
      active = false;
      alive.current = false;
    };
  }, [path, key, retry]);

  useEffect(
    () => () => {
      if (preview) URL.revokeObjectURL(preview.url);
    },
    [preview],
  );

  useEffect(() => {
    if (!dirty || !warning) return;
    function protect(e: BeforeUnloadEvent) {
      e.preventDefault();
      e.returnValue = true;
    }
    window.addEventListener("beforeunload", protect);
    return () => window.removeEventListener("beforeunload", protect);
  }, [dirty, warning]);

  function edit(text: string) {
    if (!base || saving) return;
    setSource(text);
    setRestored(false);
    setError("");
    if (!conflict && text === base.source) draft();
    else if (!conflict) draft({ source: text, version: base.version });
    else draft({ source: text, version: -1 });
  }

  async function persist() {
    if (!base || saving || !dirty || conflict) return;
    setSaving(true);
    setError("");
    try {
      // Read the 409 payload so the user can compare without replacing the editor.
      const response = await fetch("/api/" + path, {
        method: "PUT",
        headers: { "X-Pixnix": "1", "Content-Type": "application/json" },
        body: JSON.stringify({ source, version: base.version }),
      });
      const body = await response.json().catch(() => null);
      if (!alive.current) return;
      if (response.status === 409 && body?.current) {
        if (body.current.source !== source) {
          setConflict(body.current);
          return;
        }
        setBase(body.current);
      } else if (!response.ok || body?.source !== source) {
        throw Error(
          typeof body?.detail === "string"
            ? body.detail
            : `保存失败（${response.status}），请重试。`,
        );
      } else setBase(body);
      draft();
      setRestored(false);
    } catch (e) {
      setError(fail(e));
    } finally {
      setSaving(false);
    }
  }

  async function render(kind: "preview" | "pdf", page = 1) {
    if (rendering) return;
    setRendering(kind);
    setError("");
    try {
      const endpoint = kind === "pdf" ? "/pdf" : `/preview?page=${page}`;
      const response = await request(path + endpoint, { source });
      const blob = await response.blob();
      if (!alive.current) return;
      if (kind === "pdf") save(blob, file + ".pdf");
      else {
        if (blob.type !== "image/png") throw Error("未收到 PNG 预览，请重试。");
        setPreview({
          source,
          page,
          pages: Number(response.headers.get("X-Page-Count")),
          url: URL.createObjectURL(blob),
        });
      }
    } catch (e) {
      setError(fail(e));
    } finally {
      setRendering(null);
    }
  }

  if (!base)
    return error ? (
      <div className="row wrap" role="alert">
        <span className="error">读取笔记失败 · {error}</span>
        <button className="border" onClick={() => setRetry(retry + 1)}>
          重试
        </button>
      </div>
    ) : (
      <Busy text="正在读取笔记…" />
    );

  return (
    <section
      className="notebook"
      aria-label="Typst 笔记"
      onKeyDown={(e) => {
        if (e.nativeEvent.isComposing || !(e.metaKey || e.ctrlKey)) return;
        if (e.key.toLowerCase() === "s") {
          e.preventDefault();
          void persist();
        } else if (e.key === "Enter") {
          e.preventDefault();
          void render("preview");
        }
      }}
    >
      <div className="row space">
        <strong className="truncate" title={paper.title}>
          {paper.title}
        </strong>
        <span className="nbStatus" role="status">
          {saving
            ? "保存中…"
            : conflict
              ? "版本冲突"
              : restored
                ? "已恢复未保存的草稿"
                : dirty
                  ? "未保存"
                  : base.version
                    ? `已保存 · v${base.version}`
                    : "新笔记"}
        </span>
      </div>
      <div className="row wrap nbTools">
        <button
          className="primary"
          disabled={!dirty || saving || !!conflict}
          onClick={persist}
          title="保存到文献库 (Ctrl/⌘ S)"
        >
          <Save />
          保存
        </button>
        <button
          className="border"
          disabled={!!rendering || !source.trim()}
          onClick={() => render("preview")}
          title="编译当前源码 (Ctrl/⌘ Enter)"
        >
          <Play />
          预览
        </button>
        <div className="grow" />
        <button
          onClick={() =>
            save(
              new Blob([source], { type: "text/plain;charset=utf-8" }),
              file + ".typ",
            )
          }
        >
          <Download />
          导出 .typ
        </button>
        <button
          disabled={!!rendering || !source.trim()}
          onClick={() => render("pdf")}
        >
          <Download />
          {rendering === "pdf" ? "导出中…" : "导出 PDF"}
        </button>
      </div>
      {warning && dirty && (
        <p role="alert" className="error">
          {warning}
        </p>
      )}
      {error && (
        <p className="error nbError" role="alert">
          {error}
        </p>
      )}
      {conflict && (
        <div className="box nbConflict">
          <p role="alert">
            文献库已有 v{conflict.version}
            。下方是库中源码，请将需要的内容合并到编辑区。
          </p>
          <textarea
            readOnly
            rows={4}
            aria-label="文献库中的最新源码"
            value={conflict.source}
          />
          <div className="row wrap">
            <button
              className="border"
              onClick={() => {
                setBase(conflict);
                setConflict(undefined);
                draft(
                  source === conflict.source
                    ? undefined
                    : { source, version: conflict.version },
                );
                setRestored(false);
                editor.current?.focus();
              }}
            >
              保留编辑内容，继续保存前核对
            </button>
            <button
              onClick={() => {
                save(new Blob([source]), file + " - 草稿.typ");
                setBase(conflict);
                setSource(conflict.source);
                setConflict(undefined);
                setRestored(false);
                draft();
              }}
            >
              下载草稿并使用库中版本
            </button>
          </div>
        </div>
      )}
      <div className="nbPanes">
        <div className="nbPane">
          <div className="row space nbBar">
            <label htmlFor="nbSource">Typst 源码</label>
            {!source && (
              <button
                disabled={saving}
                onClick={() => {
                  edit(template);
                  editor.current?.focus();
                }}
              >
                插入阅读模板
              </button>
            )}
            {!!source && (
              <small>{source.length.toLocaleString()} / 250,000</small>
            )}
          </div>
          <textarea
            id="nbSource"
            ref={editor}
            aria-describedby="nbHelp"
            className="nbSource"
            readOnly={saving}
            spellCheck={false}
            autoCapitalize="off"
            autoCorrect="off"
            maxLength={250000}
            value={source}
            onChange={(e) => edit(e.target.value)}
            placeholder={
              "= 阅读笔记\n\n在这里写下你的想法…\n\n公式示例  $ E = m c^2 $"
            }
          />
        </div>
        <Split name="notebook" />
        <div className="nbPane">
          <div className="row nbBar tight">
            <span className="grow" role="status">
              {stale ? "预览待更新" : "排版预览"}
            </span>
            {preview && (
              <>
                <button
                  aria-label="上一页"
                  disabled={!!rendering || stale || preview.page === 1}
                  onClick={() => render("preview", preview.page - 1)}
                >
                  <ChevronLeft />
                </button>
                <span aria-live="polite">
                  {preview.page} / {preview.pages}
                </span>
                <button
                  aria-label="下一页"
                  disabled={
                    !!rendering || stale || preview.page >= preview.pages
                  }
                  onClick={() => render("preview", preview.page + 1)}
                >
                  <ChevronRight />
                </button>
                <button
                  aria-label={zoom ? "适应宽度" : "放大预览"}
                  onClick={() => setZoom(!zoom)}
                >
                  {zoom ? <ZoomOut /> : <ZoomIn />}
                </button>
              </>
            )}
          </div>
          <div
            key={preview?.url}
            className="nbCanvas scroll"
            tabIndex={0}
            role="region"
            aria-label="排版结果"
            aria-busy={rendering === "preview"}
          >
            {rendering === "preview" ? (
              <Busy text="Typst 正在编译…" />
            ) : preview ? (
              <img
                className={zoom ? "nbZoom" : ""}
                src={preview.url}
                alt={`笔记预览，第 ${preview.page} 页，共 ${preview.pages} 页`}
              />
            ) : (
              <p>
                点击「预览」查看排版效果
                <br />
                <kbd>Ctrl / ⌘ + Enter</kbd>
              </p>
            )}
          </div>
        </div>
      </div>
      <p className="note" id="nbHelp">
        草稿暂存在此浏览器，按 Ctrl / ⌘ + S
        保存到文献库。预览和导出使用当前源码，离线编译不支持外部文件或包。
      </p>
    </section>
  );
}
