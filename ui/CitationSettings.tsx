import { useEffect, useRef, useState } from "react";
import {
  CircleMinus,
  Plus,
  Download,
  Check,
  ExternalLink,
  Search,
} from "lucide-react";
import { api, fail, useDesk, save } from "./core";
import type { PanelProps } from "./Preferences";

type Style = { id: string; title: string; updated: string };
type Matches = { items: Style[]; matches: number; count: number };
type Preview = { entries: string[]; inline: string[] };
export default function CitationSettings({ value: v, edit }: PanelProps) {
  const { papers } = useDesk();
  const [installed, rows] = useState<Style[]>([]),
    [more, browse] = useState(false),
    [q, search] = useState(""),
    [offset, move] = useState(0),
    [results, matches] = useState<Matches>(),
    [message, warn] = useState(""),
    [busy, working] = useState(false),
    [source, code] = useState<string>(),
    [preview, render] = useState<Preview>(),
    [pid, paper] = useState(papers[0]?.id || "");
  const file = useRef<HTMLInputElement>(null);
  useEffect(() => {
    api<Style[]>("styles/installed")
      .then(rows)
      .catch((e) => warn(fail(e)));
  }, []);
  useEffect(() => {
    if (!more) return;
    let live = true;
    matches(undefined);
    const timer = setTimeout(
      () =>
        api<Matches>(
          "styles/search?q=" + encodeURIComponent(q) + "&offset=" + offset,
        )
          .then((r) => {
            if (live) matches(r);
          })
          .catch((e) => {
            if (live) warn(fail(e));
          }),
      180,
    );
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [q, more, offset]);
  function clear() {
    render(undefined);
    code(undefined);
    warn("");
  }
  async function run(fn: () => Promise<void>) {
    working(true);
    warn("");
    try {
      await fn();
    } catch (e) {
      warn(fail(e));
    } finally {
      working(false);
    }
  }
  async function install(item: { id: string } | { source: string }) {
    const added = await api<Style>("styles", item);
    rows(await api<Style[]>("styles/installed"));
    if ("source" in item) edit({ style: added.id });
    browse(false);
    clear();
  }
  function remove(s?: Style) {
    if (
      !confirm(
        s
          ? `移除「${s.title}」？如有自定义修改，请先导出 CSL。`
          : "将恢复内置样式，并移除其他样式。请先导出需要保留的自定义 CSL。",
      )
    )
      return;
    run(async () => {
      const next = await (s
        ? api<Style[]>("styles/" + s.id, undefined, "DELETE")
        : api<Style[]>("styles/reset", {}));
      rows(next);
      clear();
      if (!s || !next.some((r) => r.id === v.style))
        edit({ style: next[0].id });
    });
  }
  function showPreview() {
    run(async () =>
      render(
        await api<Preview>("styles/preview", {
          pid,
          id: v.style,
          source,
          includeUrl: v.includeUrl,
        }),
      ),
    );
  }
  return (
    <>
      <section>
        <div className="row space">
          <h3>样式管理器</h3>
          <small>{installed.length} 个已添加</small>
        </div>
        <label className="field">
          默认引用样式
          <select
            value={v.style}
            onChange={(e) => {
              edit({ style: e.target.value });
              clear();
            }}
          >
            {installed.map((s) => (
              <option key={s.id} value={s.id}>
                {s.title}
              </option>
            ))}
          </select>
        </label>
        <div className="styleTable">
          <div className="row styleHeading">
            <span className="grow">标题</span>
            <span>最后更新</span>
          </div>
          <div className="scroll">
            {installed.map((s) => (
              <div className="row tight" key={s.id}>
                <button
                  className={"grow " + (s.id === v.style ? "active" : "")}
                  title={s.title}
                  onClick={() => {
                    edit({ style: s.id });
                    clear();
                  }}
                >
                  <span className="truncate grow">{s.title}</span>
                  {s.id === v.style && <Check className="small" />}
                </button>
                <small>{s.updated || "—"}</small>
                <button
                  disabled={busy || installed.length === 1}
                  title={"移除 " + s.title}
                  onClick={() => remove(s)}
                >
                  <CircleMinus className="small" />
                </button>
              </div>
            ))}
          </div>
        </div>
        <div className="row wrap tight">
          <button onClick={() => remove()} disabled={busy}>
            恢复默认样式
          </button>
          <div className="grow" />
          <input
            type="file"
            hidden
            ref={file}
            accept=".csl"
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (f)
                run(async () => {
                  if (f.size > 524288) throw Error("CSL 文件不能超过 512 KB");
                  await install({ source: await f.text() });
                });
            }}
          />
          <button
            className="border"
            disabled={busy}
            onClick={() => file.current?.click()}
          >
            从文件添加
          </button>
          <button className="border" onClick={() => browse(!more)}>
            <Search />
            {more ? "收起目录" : "获取更多样式"}
          </button>
        </div>
        {more && (
          <div className="stack box">
            <input
              type="search"
              placeholder="搜索期刊或样式"
              value={q}
              autoFocus
              onChange={(e) => {
                search(e.target.value);
                move(0);
              }}
            />
            {results ? (
              <>
                <div className="row">
                  <small className="grow">
                    匹配 {results.matches.toLocaleString()} /{" "}
                    {results.count.toLocaleString()} 个本地样式
                  </small>
                  <button disabled={!offset} onClick={() => move(offset - 60)}>
                    上一页
                  </button>
                  <button
                    disabled={offset + 60 >= results.matches}
                    onClick={() => move(offset + 60)}
                  >
                    下一页
                  </button>
                </div>
                <div className="scroll styleResults" key={q + offset}>
                  {results.items.map((s) => {
                    const exists = installed.some((r) => s.id === r.id);
                    return (
                      <button
                        key={s.id}
                        disabled={busy || exists}
                        onClick={() => run(() => install({ id: s.id }))}
                        title={"添加 " + s.title}
                      >
                        <span className="truncate grow">{s.title}</span>
                        {exists ? <Check /> : <Plus />}
                      </button>
                    );
                  })}
                </div>
              </>
            ) : (
              <small>正在查找本地 CSL 样式…</small>
            )}
          </div>
        )}
        <small>
          样式的添加、移除和恢复立即生效。默认样式在保存设置后生效。
        </small>
        {message && (
          <p className="error" role="alert">
            {message}
          </p>
        )}
      </section>
      <section>
        <h3>引注选项</h3>
        <div className="row wrap">
          <span>Word 引注对话框</span>
          {(
            [
              ["last", "上次使用"],
              ["library", "文库模式"],
              ["list", "列表模式"],
            ] as const
          ).map(([id, label]) => (
            <label key={id} className="row tight">
              <input
                type="radio"
                name="citeMode"
                checked={v.citeMode === id}
                onChange={() => edit({ citeMode: id })}
              />
              {label}
            </label>
          ))}
        </div>
        <label className="row">
          <input
            type="checkbox"
            checked={v.includeUrl}
            onChange={(e) => {
              edit({ includeUrl: e.target.checked });
              render(undefined);
            }}
          />
          在参考文献中包含有页码文章的网址
        </label>
        <small>
          未勾选时，仅为没有页码的文献附加网址。DOI 仍遵循所选样式。
        </small>
      </section>
      <section>
        <h3>样式工具</h3>
        <div className="row wrap">
          <select
            aria-label="预览文献"
            className="grow"
            value={pid}
            onChange={(e) => {
              paper(e.target.value);
              render(undefined);
            }}
          >
            <option value="">示例论文</option>
            {papers.map((p) => (
              <option key={p.id} value={p.id}>
                {p.title}
              </option>
            ))}
          </select>
          <button
            className="border"
            disabled={busy || v.style === "plain"}
            onClick={() =>
              run(async () => {
                render(undefined);
                code(
                  source === undefined
                    ? (
                        await api<{ source: string }>(
                          "styles/" + v.style + "/source",
                        )
                      ).source
                    : undefined,
                );
              })
            }
          >
            {source === undefined ? "样式编辑器" : "关闭编辑器"}
          </button>
          <button className="border" disabled={busy} onClick={showPreview}>
            样式预览
          </button>
        </div>
        {source !== undefined && (
          <>
            <textarea
              className="cslSource"
              spellCheck={false}
              aria-label="CSL 源码"
              rows={10}
              value={source}
              onChange={(e) => {
                code(e.target.value);
                render(undefined);
              }}
            />
            <div className="row wrap">
              <small className="grow">
                修改标题后另存为新样式，原样式保留。
              </small>
              <button
                onClick={() =>
                  save(
                    new Blob([source], { type: "application/xml" }),
                    v.style + ".csl",
                  )
                }
              >
                导出 CSL
              </button>
              <button
                className="border"
                disabled={busy || !source}
                onClick={() => run(() => install({ source }))}
              >
                另存为新样式
              </button>
            </div>
          </>
        )}
        {preview && (
          <div role="status" className="box note">
            文内引注　{preview.inline[0]}
            <p>{preview.entries[0]}</p>
          </div>
        )}
      </section>
      <section>
        <h3>Microsoft Word 加载项</h3>
        <p className="note">
          在 Word 中搜索文献、插入引注和刷新书目。需在 Word 所在电脑启动本机
          HTTPS 服务，并在 Word 中加载清单。
        </p>
        <div className="row wrap">
          <a
            className="button border"
            href="/word/manifest.xml"
            download="Pixnix.xml"
          >
            <Download />
            下载 Word 加载项清单
          </a>
          <a
            target="_blank"
            rel="noreferrer"
            className="button link"
            href="/word/README.md"
          >
            安装说明
            <ExternalLink className="small" />
          </a>
        </div>
      </section>
    </>
  );
}
