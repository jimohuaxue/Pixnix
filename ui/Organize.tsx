import { useId, useState, useEffect, type FormEvent } from "react";
import {
  ChevronRight,
  FolderClosed,
  FolderOpen,
  MoreHorizontal,
  Plus,
  X,
} from "lucide-react";
import { api, fail, Modal, useDesk, type Paper } from "./core";

export function inside(path: string, parent: string) {
  return path === parent || path.startsWith(parent + "/");
}
const parentOf = (path: string) => path.split("/").slice(0, -1).join("/");
const leaf = (path: string) => path.split("/").at(-1)!;
const join = (parent: string, name: string) =>
  [parent, ...name.split("/").map((s) => s.trim())]
    .filter((s, i) => i || s)
    .join("/");

export function Categories({
  scope,
  choose,
  onDropFiles,
  papers,
}: {
  papers: Paper[];
  scope: string;
  choose: (filter: string) => void;
  onDropFiles: (files: File[], target: string) => void;
}) {
  const { folders, refresh } = useDesk();
  const [collapsed, setCollapsed] = useState<string[]>([]);
  const [dialog, open] = useState<{
    old: string;
    parent: string;
    name: string;
  }>();
  const [error, err] = useState("");
  const [saving, busy] = useState(false);
  const [hover, over] = useState("");
  useEffect(() => {
    setCollapsed((prev) => prev.filter((f) => !inside(scope, f)));
  }, [scope]);
  const children = new Map<string, string[]>();
  const counts = new Map<string, number>();
  for (const f of folders) {
    const parent = parentOf(f);
    if (!children.has(parent)) children.set(parent, []);
    children.get(parent)!.push(f);
  }
  for (const p of papers) {
    for (let f = p.collection; f; f = parentOf(f))
      counts.set(f, (counts.get(f) || 0) + 1);
  }
  function edit(path = "", parent = parentOf(path)) {
    err("");
    open({ old: path, parent, name: leaf(path) });
  }
  async function save(remove = false) {
    if (!dialog || saving) return;
    const { old, parent, name } = dialog;
    const path = join(parent, name);
    busy(true);
    err("");
    try {
      if (remove) await api("collections", { path: old }, "DELETE");
      else if (!old) await api("collections", { path });
      else if (old !== path)
        await api("collections", { path: old, target: path }, "PATCH");
      await refresh();
      choose(
        remove
          ? parentOf(old)
            ? "/" + parentOf(old)
            : "全部文献"
          : "/" + path,
      );
      open(undefined);
    } catch (e) {
      err(fail(e));
    } finally {
      busy(false);
    }
  }
  function branch(parent: string, depth = 0): React.ReactNode {
    return children.get(parent)?.map((f) => {
      const expanded = !collapsed.includes(f),
        group = children.has(f);
      return (
        <div key={f}>
          <div
            className={
              "treeLine " +
              (scope === f ? "current " : "") +
              (hover === f ? "dropping" : "")
            }
            style={{ paddingLeft: Math.min(depth, 7) * 13 }}
            onDragOver={(e) => {
              if (e.dataTransfer.types.includes("Files")) {
                e.preventDefault();
                over(f);
              }
            }}
            onDragLeave={() => over("")}
            onDrop={(e) => {
              e.preventDefault();
              e.stopPropagation();
              over("");
              onDropFiles(Array.from(e.dataTransfer.files), f);
            }}
          >
            {group ? (
              <button
                title={(expanded ? "折叠 " : "展开 ") + f}
                aria-expanded={expanded}
                className="twisty"
                onClick={() =>
                  setCollapsed(
                    expanded
                      ? [...collapsed, f]
                      : collapsed.filter((p) => p !== f),
                  )
                }
              >
                <ChevronRight />
              </button>
            ) : (
              <span className="treegap" />
            )}
            <button
              className="folderName grow"
              title={f}
              onClick={() => choose("/" + f)}
            >
              {scope === f ? <FolderOpen /> : <FolderClosed />}
              <span className="truncate">{leaf(f)}</span>
              <small>{counts.get(f) || 0}</small>
            </button>
            <button
              className="treeAction"
              title={"管理分类 " + f}
              onClick={() => edit(f)}
            >
              <MoreHorizontal />
            </button>
          </div>
          {expanded && branch(f, depth + 1)}
        </div>
      );
    });
  }
  return (
    <>
      <h4 className="row space treeTitle">
        文献分类
        <button title="新建分类" onClick={() => edit()}>
          <Plus />
        </button>
      </h4>
      {folders.length ? (
        branch("")
      ) : (
        <p className="note">用右侧加号建立分类和子分类。</p>
      )}
      {scope && (
        <button className="newChild" onClick={() => edit("", scope)}>
          <Plus />
          新建子分类
        </button>
      )}
      {dialog && (
        <Modal
          title={dialog.old ? "管理分类" : "新建分类"}
          close={() => !saving && open(undefined)}
        >
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              save();
            }}
          >
            <label className="field">
              上级分类
              <select
                value={dialog.parent}
                onChange={(e) => open({ ...dialog, parent: e.target.value })}
              >
                <option value="">顶层分类</option>
                {folders
                  .filter((f) => !dialog.old || !inside(f, dialog.old))
                  .map((f) => (
                    <option key={f}>{f}</option>
                  ))}
              </select>
            </label>
            <label className="field">
              分类名称
              <input
                required
                autoFocus
                value={dialog.name}
                placeholder="例如 课程/硅光子学/实验"
                onChange={(e) => open({ ...dialog, name: e.target.value })}
              />
            </label>
            <p className="note">
              {dialog.old
                ? "修改名称或上级分类时，所有下级分类和论文一起移动。"
                : "可用 / 连续创建多级分类。空分类也会保留。"}
            </p>
            {error && <p className="error">{error}</p>}
            <div className="row wrap foot">
              {dialog.old && (
                <>
                  <button
                    type="button"
                    disabled={saving}
                    className="danger"
                    onClick={() => save(true)}
                  >
                    删除空分类
                  </button>
                  <button type="button" onClick={() => edit("", dialog.old)}>
                    新建子分类
                  </button>
                </>
              )}
              <div className="grow" />
              <button
                className="primary"
                disabled={saving || !dialog.name.trim()}
              >
                {dialog.old ? "保存" : "创建"}
              </button>
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}

const parseTags = (s: string) => [
  ...new Set(
    s
      .split(/[,，;；\n]/)
      .map((t) => t.trim())
      .filter(Boolean),
  ),
];
export function TagEditor({ paper }: { paper: Paper }) {
  const { edit, toast, papers } = useDesk();
  const suggestions = useId();
  const [text, set] = useState(""),
    [saving, busy] = useState(false);
  async function save(tags: string[]) {
    if (saving) return;
    busy(true);
    try {
      await edit(paper, { tags: [...new Set(tags)] });
      set("");
    } catch (e) {
      toast(fail(e));
    } finally {
      busy(false);
    }
  }
  return (
    <section className="quickTags">
      <h4>我的标签</h4>
      <div className="row wrap tight">
        {paper.tags.map((t) => (
          <button
            className="tag"
            disabled={saving}
            key={t}
            title={"移除标签 " + t}
            onClick={() => save(paper.tags.filter((v) => v !== t))}
          >
            {t}
            <X className="small" />
          </button>
        ))}
      </div>
      <form
        className="row tight"
        onSubmit={(e) => {
          e.preventDefault();
          if (text.trim()) save([...paper.tags, ...parseTags(text)]);
        }}
      >
        <input
          className="grow"
          value={text}
          onChange={(e) => set(e.target.value)}
          placeholder="添加标签，回车确认"
          list={suggestions}
          disabled={saving}
        />
        <button
          className="border"
          title="添加标签"
          disabled={saving || !text.trim()}
        >
          <Plus />
        </button>
      </form>
      <datalist id={suggestions}>
        {[...new Set(papers.flatMap((p) => p.tags))]
          .filter((t) => !paper.tags.includes(t))
          .map((t) => (
            <option key={t}>{t}</option>
          ))}
      </datalist>
    </section>
  );
}

export function Batch({
  ids,
  mode,
  scope,
  finish,
}: {
  ids: string[];
  mode: "move" | "tag";
  scope: string;
  finish: (filter?: string) => void;
}) {
  const { folders, refresh } = useDesk();
  const [value, set] = useState(mode === "move" ? scope : ""),
    [remove, toggle] = useState(false),
    [error, err] = useState(""),
    [saving, busy] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (saving) return;
    busy(true);
    err("");
    const path = value.trim() ? join("", value) : "";
    try {
      await api("organize", {
        ids,
        ...(mode === "move"
          ? { collection: path }
          : { [remove ? "remove" : "add"]: parseTags(value) }),
      });
      await refresh();
      finish(mode === "move" ? (path ? "/" + path : "全部文献") : "");
    } catch (e) {
      err(fail(e));
    } finally {
      busy(false);
    }
  }
  return (
    <Modal
      title={
        (mode === "tag" ? "批量打标签" : "移动文献") +
        " · " +
        ids.length +
        " 篇"
      }
      close={() => !saving && finish()}
    >
      <form className="stack" onSubmit={submit}>
        {mode === "move" ? (
          <>
            <label className="field">
              目标分类
              <input
                autoFocus
                list="batch-folders"
                value={value}
                onChange={(e) => set(e.target.value)}
                placeholder="留空移回未分类"
              />
            </label>
            <datalist id="batch-folders">
              {folders.map((f) => (
                <option key={f}>{f}</option>
              ))}
            </datalist>
          </>
        ) : (
          <>
            <label className="field">
              标签名称
              <input
                autoFocus
                required
                value={value}
                onChange={(e) => set(e.target.value)}
                placeholder="多项用逗号分隔"
              />
            </label>
            <label className="row">
              <input
                type="checkbox"
                checked={remove}
                onChange={(e) => toggle(e.target.checked)}
              />
              移除这些标签
            </label>
          </>
        )}
        {error && <p className="error">{error}</p>}
        <div className="row end">
          <button
            className="primary"
            disabled={saving || (mode === "tag" && !parseTags(value).length)}
          >
            应用
          </button>
        </div>
      </form>
    </Modal>
  );
}
