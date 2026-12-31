import { useEffect, useState } from "react";
import {
  BookOpen,
  FolderOpen,
  Settings2,
  Quote,
  SlidersHorizontal,
  Database,
  Check,
} from "lucide-react";
import { api, fail, useDesk, type Preferences } from "./core";
import CitationSettings from "./CitationSettings";
import Appearance from "./Appearance";
import DesktopUpdates from "./DesktopUpdates";
import {resetPanes} from "./Split";
import "./preferences.css";

const tabs = [
  ["常规", Settings2],
  ["引用", Quote],
  ["高级", SlidersHorizontal],
] as const;
export type PanelProps = {
  value: Preferences;
  edit: (patch: Partial<Preferences>) => void;
};
export default function PreferencePanel() {
  const { prefs, setPrefs, pop, toast } = useDesk();
  const [tab, show] = useState("常规"),
    [value, set] = useState<Preferences>(() => {
      const layout = localStorage.getItem("layout") as Preferences["layout"];
      const size = Number(localStorage.getItem("size"));
      return {
        ...prefs,
        layout: ["双栏", "上下", "原文", "中文"].includes(layout)
          ? layout
          : prefs.layout,
        size:
          Number.isInteger(size) && size >= 14 && size <= 24
            ? size
            : prefs.size,
      };
    }),
    [error, warn] = useState(""),
    [busy, working] = useState(false);
  function edit(patch: Partial<Preferences>) {
    set((p) => ({ ...p, ...patch }));
    warn("");
  }
  async function save() {
    working(true);
    try {
      const saved = await api<Preferences>("preferences", value, "PUT");
      localStorage.removeItem("layout");
      localStorage.removeItem("size");
      setPrefs(saved);
      pop(null);
      toast("设置已保存");
    } catch (e) {
      warn(fail(e));
    } finally {
      working(false);
    }
  }
  return (
    <div className="preferences">
      <nav className="prefTabs row" role="tablist" aria-label="设置分类">
        {tabs.map(([label, Icon]) => (
          <button
            role="tab"
            aria-selected={tab === label}
            onClick={() => show(label)}
            key={label}
          >
            <Icon />
            {label}
          </button>
        ))}
      </nav>
      <div className="prefBody scroll" role="tabpanel" key={tab}>
        {tab === "常规" ? (
          <General value={value} edit={edit} />
        ) : tab === "引用" ? (
          <CitationSettings value={value} edit={edit} />
        ) : (
          <Advanced value={value} edit={edit} />
        )}
      </div>
      <div className="prefFooter row">
        <div className="error grow" role="alert">
          {error}
        </div>
        <button onClick={() => pop(null)}>关闭</button>
        <button className="primary" onClick={save} disabled={busy}>
          <Check />
          保存设置
        </button>
      </div>
    </div>
  );
}
function General({ value: v, edit }: PanelProps) {
  const [restored, reset] = useState(false);
  return (
    <>
      <DesktopUpdates />
      <Appearance />
      <section>
        <h3>文献库</h3>
        <div className="grid">
          <label className="field">
            启动时打开
            <select
              value={v.startup}
              onChange={(e) =>
                edit({ startup: e.target.value as Preferences["startup"] })
              }
            >
              <option value="library">文献库</option>
              <option value="recent">最近打开的正文</option>
            </select>
          </label>
          <label className="field">
            默认排序
            <select
              value={v.sort}
              onChange={(e) => edit({ sort: e.target.value })}
            >
              {["最近打开", "添加时间", "发表时间", "标题"].map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </label>
        </div>
      </section>
      <section>
        <h3>阅读器</h3>
        <div className="grid">
          <label className="field">
            阅读布局
            <select
              value={v.layout}
              onChange={(e) =>
                edit({ layout: e.target.value as Preferences["layout"] })
              }
            >
              {["双栏", "上下", "原文", "中文"].map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </label>
          <label className="field">
            阅读字号
            <select
              value={v.size}
              onChange={(e) => edit({ size: Number(e.target.value) })}
            >
              {Array.from({ length: 11 }, (_, i) => (
                <option key={i} value={14 + i}>
                  {14 + i} px
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="box prefSample">
          <small className="row">
            <BookOpen />
            排版预览
          </small>
          <div
            style={{
              fontSize: v.size,
              display: "grid",
              gridTemplateColumns: v.layout === "双栏" ? "1fr 1fr" : "1fr",
            }}
          >
            {v.layout !== "中文" && (
              <span>Light travels through a silicon waveguide.</span>
            )}
            {v.layout !== "原文" && <span>光在硅波导中传播。</span>}
          </div>
        </div>
        <label className="row">
          <input
            type="checkbox"
            checked={v.resume}
            onChange={(e) => edit({ resume: e.target.checked })}
          />
          重新打开论文时，回到本浏览器上次阅读的位置
        </label>
        <div className="row wrap"><button className="border" onClick={()=>{resetPanes();reset(true)}}>恢复默认面板大小</button><small>{restored?'已恢复默认大小':'拖动分隔线调整大小，双击恢复。尺寸保存在本浏览器。'}</small></div>
      </section>
    </>
  );
}

type StorageInfo = {
  path: string;
  profile: string;
  bytes: number;
  pending?: string;
  action?: string;
  error?: string;
};
function Advanced({ value: v, edit }: PanelProps) {
  const [storage, info] = useState<StorageInfo>(),
    [path, input] = useState(""),
    [choosing, choose] = useState(false),
    [msg, note] = useState(""),
    [error, warn] = useState(""),
    [busy, working] = useState(false);
  useEffect(() => {
    api<StorageInfo>("storage")
      .then(info)
      .catch((e) => warn(fail(e)));
  }, []);
  async function run(op: "check" | "open" | "change" | "cancel") {
    working(true);
    note("");
    warn("");
    try {
      if (op === "check") {
        const r = await api<{ papers: number; documents: number }>(
          "storage/check",
          {},
        );
        note(`完整性检查通过 · ${r.papers} 条文献，${r.documents} 份文档`);
      } else if (op === "open") await api("storage/open", {});
      else if (op === "cancel")
        info(await api<StorageInfo>("storage", undefined, "DELETE"));
      else {
        const result = await api<StorageInfo>("storage/inspect", { path });
        const action =
          result.action === "open"
            ? "打开已有库，不会合并两个库"
            : "把当前文献库复制到空目录，保留原库";
        if (
          !confirm(
            `重启 Pixnix 后将${action}。\n目标：${result.pending}\n请先备份，并在重启前关闭 Word 等其他 Pixnix 服务。确认切换？`,
          )
        )
          return;
        info(
          await api<StorageInfo>(
            "storage",
            { path: result.pending, action: result.action },
            "PUT",
          ),
        );
        choose(false);
      }
    } catch (e) {
      warn(fail(e));
    } finally {
      working(false);
    }
  }
  return (
    <>
      <section>
        <h3>数据存储位置</h3>
        <div className="row prefPath">
          <FolderOpen />
          {storage?.path || "正在读取目录…"}
        </div>
        <div className="row wrap">
          <button
            className="border"
            disabled={busy}
            onClick={() => run("open")}
          >
            打开数据文件夹
          </button>
          <button
            className="border"
            disabled={busy}
            onClick={() => choose(!choosing)}
          >
            {choosing ? "取消选择" : "使用自定义位置"}
          </button>
        </div>
        {choosing && (
          <div className="stack box">
            <label className="field">
              目标文件夹
              <input
                value={path}
                onChange={(e) => input(e.target.value)}
                placeholder="已有目录的绝对路径"
              />
            </label>
            <p className="note">
              选择空目录会复制文献库。选择已有 Pixnix
              库则直接切换。原库不会删除。模型、代理和网盘配置仍保留在{" "}
              {storage?.profile}。请勿选择正在同步的目录。
            </p>
            <button
              className="border"
              disabled={!path || busy}
              onClick={() => run("change")}
            >
              检查并安排切换
            </button>
          </div>
        )}
        {storage?.pending && (
          <div className="box note">
            已安排重启后{storage.action === "open" ? "打开" : "复制到"}：
            {storage.pending}
            <button
              className="link"
              disabled={busy}
              onClick={() => run("cancel")}
            >
              取消切换
            </button>
          </div>
        )}
        {storage?.error && (
          <div className="error">上次切换未完成：{storage.error}</div>
        )}
      </section>
      <section>
        <h3>数据库维护</h3>
        <div className="row wrap">
          <button
            className="border"
            disabled={busy}
            onClick={() => run("check")}
          >
            <Database />
            检查数据库完整性
          </button>
          {storage && (
            <small>
              SQLite 主文件 · {(storage.bytes / 1048576).toFixed(1)} MB
            </small>
          )}
        </div>
        {(busy || msg) && (
          <div role="status" className="note">
            {busy ? "处理中…" : msg}
          </div>
        )}
      </section>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <section>
        <h3>网络代理</h3>
        <div className="grid">
          <label className="field">
            连接方式
            <select
              value={v.proxyMode}
              onChange={(e) =>
                edit({ proxyMode: e.target.value as Preferences["proxyMode"] })
              }
            >
              <option value="system">跟随系统环境</option>
              <option value="direct">直接连接</option>
              <option value="manual">手动设置</option>
            </select>
          </label>
          {v.proxyMode === "manual" && (
            <label className="field">
              代理地址
              <input
                placeholder="http://127.0.0.1:8080"
                value={v.proxy}
                onChange={(e) => edit({ proxy: e.target.value })}
              />
            </label>
          )}
        </div>
        <p className="note">
          仅代理 Crossref 和公网 HTTPS 模型请求。本机、内网 IP 和 HTTP
          请求直连。代理地址请勿包含账号或密码。
        </p>
      </section>
    </>
  );
}
