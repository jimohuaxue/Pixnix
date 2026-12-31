import { useState, useEffect, useRef } from "react";
import { LoaderCircle, Plug, Check, RefreshCw } from "lucide-react";
import { api, useDesk, fail, type Config } from "./core";

type Model = {
  id: string;
  context: number | null;
  input?: number | null;
  output: number | null;
  features?: string[];
};
const fmt = (n?: number | null) => (n ? n.toLocaleString("en-US") : "未报告");

export default function Settings() {
  const { cfg, setCfg } = useDesk(),
    [base, url] = useState(cfg.base),
    [model, pick] = useState(cfg.model),
    [key, secret] = useState(""),
    [clear, reset] = useState(false),
    [err, error] = useState(""),
    [test, out] = useState(""),
    [busy, wait] = useState(false);
  const [models, list] = useState<Model[] | null>(null),
    [term, filter] = useState(""),
    [loading, spin] = useState(false),
    [warning, warn] = useState("");
  const [context, windowSize] = useState<number | null>(cfg.context),
    [output, limit] = useState<number | null>(cfg.output),
    [manual, override] = useState(cfg.manual);
  const seq = useRef(0);
  const selected = models?.find((x) => x.id === model);
  function resetCatalog() {
    seq.current++;
    list(null);
    spin(false);
    warn("");
    out("");
    error("");
    override(false);
    windowSize(null);
    limit(null);
    filter("");
  }
  async function chooseModel(row: Model, endpoint = base, keep = false) {
    const version = ++seq.current;
    spin(false);
    pick(row.id);
    out("");
    error("");
    if (keep) return;
    windowSize(row.context);
    limit(row.output);
    override(false);
    if (!row.context && row.id && endpoint) {
      try {
        const detail = await api<Model>("model-info", {
          base: endpoint,
          model: row.id,
          key,
          clear,
        });
        if (seq.current !== version) return;
        windowSize(detail.context);
        limit(detail.output ?? row.output);
        list(
          (all) =>
            all?.map((x) =>
              x.id === row.id
                ? {
                    ...x,
                    context: detail.context,
                    output: detail.output ?? row.output,
                  }
                : x,
            ) ?? null,
        );
      } catch {
        /* Compatible gateways can omit GET /models/{id}. */
      }
    }
  }
  async function detect() {
    const version = ++seq.current;
    spin(true);
    warn("");
    error("");
    out("");
    try {
      const data = await api<{ base: string; models: Model[] }>("models", {
        base,
        key,
        clear,
      });
      if (seq.current !== version) return;
      url(data.base);
      list(data.models);
      filter("");
      const active =
        data.models.find((x) => x.id === model) ||
        (!model && data.models.length === 1 ? data.models[0] : null);
      if (active) {
        spin(false);
        await chooseModel(active, data.base, manual && model === active.id);
      } else if (!data.models.length) warn("目录为空，可手动填写模型 ID。");
      else if (model) warn("当前模型未出现在目录中，请重新选择或保留手动值。");
    } catch (e) {
      if (seq.current === version) warn(fail(e));
    } finally {
      if (seq.current === version) spin(false);
    }
  }
  useEffect(() => {
    if (!cfg.shared && cfg.configured && base && base === cfg.base && !key && !clear) detect();
    return () => {
      seq.current++;
    };
  }, []);
  async function save(test = false) {
    wait(true);
    error("");
    out("");
    try {
      const next = await api<Config>(
        "settings",
        { mode: "api", base, model, key, clear, context, output, manual },
        "PUT",
      );
      setCfg(next);
      secret("");
      reset(false);
      if (test) {
        const r = await api<{ answer: string }>("test-model", {});
        out("连接成功 · " + r.answer);
      } else out("设置已保存 · " + next.active);
    } catch (e) {
      error(fail(e));
    } finally {
      wait(false);
    }
  }
  if (cfg.shared) return (
    <div className="stack">
      <b>{cfg.active}</b>
      <p className="info">当前文献库沿用主库的模型连接。修改主库模型后，刷新此页即可查看最新选择。论文、笔记和译文仍保存在各自的库里。</p>
      {cfg.configured ? <small>{cfg.base} · 上下文 {fmt(cfg.context)}</small> : <small>请先在主库配置 API，再刷新此页。</small>}
      {test && <p className="info">{test}</p>}
      {err && <p role="alert" className="error">{err}</p>}
      <button className="border" disabled={busy || !cfg.configured} onClick={async () => {
        wait(true); error(""); out("");
        try { out((await api<{answer: string}>("test-model", {})).answer) }
        catch (e) { error(fail(e)) } finally { wait(false) }
      }}><Plug />测试当前连接</button>
    </div>
  );
  return (
    <div className="modelPanel">
      <div className="stack scroll modelFields">
        <p className="info">翻译、论文问答、题录匹配、证据提取和公式处理共用此 API。图像识别需要模型支持图片输入。{!cfg.configured && " 保存设置后才会启用。"}</p>
            <label className="field">
              服务地址 · OpenAI 兼容
              <input
                placeholder="https://example.org/v1"
                value={base}
                onChange={(e) => {
                  resetCatalog();
                  url(e.target.value);
                  secret("");
                  reset(false);
                }}
              />
              <small>
                可填写根地址或 /v1，点击探测模型自动识别。
                {/^http:\/\//i.test(base.trim())
                  ? "HTTP 不加密，密钥和论文片段会明文传输。仅可使用本机或已授权的地址。"
                  : "远程服务建议使用 HTTPS。"}
              </small>
            </label>

            <label className="field">
              API Key
              <input
                autoComplete="off"
                type="password"
                value={key}
                onChange={(e) => {
                  resetCatalog();
                  secret(e.target.value);
                  reset(false);
                }}
                placeholder={
                  cfg.hasKey && cfg.base === base
                    ? "留空沿用已保存的密钥"
                    : "无鉴权的本地服务可留空"
                }
              />
            </label>
            {cfg.hasKey && (
              <label className="row note">
                <input
                  type="checkbox"
                  checked={clear}
                  onChange={(e) => {
                    resetCatalog();
                    reset(e.target.checked);
                    secret("");
                  }}
                />
                清除已保存的密钥
              </label>
            )}
            <div className="row space wrap">
              <b>{models ? `发现 ${models.length} 个模型` : "可用模型"}</b>
              <button
                className="border"
                disabled={busy || loading || !base.trim()}
                onClick={detect}
              >
                <RefreshCw className={loading ? "spin" : ""} />
                {loading ? "正在探测…" : models ? "重新探测" : "探测模型"}
              </button>
            </div>
            {warning && (
              <p role="status" className="note">
                {warning}
              </p>
            )}
            {!!models?.length && (
              <div className="catalogBox">
                <input
                  value={term}
                  placeholder="搜索模型 ID"
                  onChange={(e) => filter(e.target.value)}
                />
                <div className="scroll catalogList">
                  {models
                    .filter((x) =>
                      x.id.toLowerCase().includes(term.trim().toLowerCase()),
                    )
                    .map((x) => (
                      <button
                        key={x.id}
                        className={x.id === model ? "active" : ""}
                        onClick={() => chooseModel(x)}
                        title={x.id}
                        aria-label={x.id}
                        aria-pressed={model === x.id}
                      >
                        <span className="grow truncate">{x.id}</span>
                        <small>{fmt(x.context)}</small>
                        {x.id === model && <Check className="small" />}
                      </button>
                    ))}
                  {!models.some((x) =>
                    x.id.toLowerCase().includes(term.trim().toLowerCase()),
                  ) && <p className="note">没有匹配项，可在下方手动填写。</p>}
                </div>
              </div>
            )}
            <label className="field">
              模型 ID
              <input
                value={model}
                onChange={(e) => {
                  seq.current++;
                  spin(false);
                  pick(e.target.value);
                  override(false);
                  windowSize(null);
                  limit(null);
                  out("");
                }}
                onBlur={() => {
                  if (!manual && model.trim() && !context)
                    chooseModel(
                      selected || {
                        id: model.trim(),
                        context: null,
                        output: null,
                      },
                    );
                }}
                placeholder="填写服务方提供的模型 ID"
              />
            </label>
            <div className="grid">
              <label className="field">
                上下文窗口
                <input
                  type="number"
                  min={512}
                  aria-label="上下文窗口"
                  placeholder="未报告"
                  value={context ?? ""}
                  onChange={(e) => {
                    seq.current++;
                    spin(false);
                    override(true);
                    windowSize(Number(e.target.value) || null);
                  }}
                />
              </label>
              <label className="field">
                最大输出
                <input
                  type="number"
                  min={1}
                  aria-label="最大输出"
                  placeholder="未报告"
                  value={output ?? ""}
                  onChange={(e) => {
                    seq.current++;
                    spin(false);
                    override(true);
                    limit(Number(e.target.value) || null);
                  }}
                />
              </label>
            </div>
            <div className="row wrap note">
              {manual
                ? "手动设置"
                : context
                  ? "端点报告"
                  : "上下文未报告，可手动设置"}{" "}
              · tokens {selected?.input && ` · 输入上限 ${fmt(selected.input)}`}{" "}
              {selected?.features?.join(" / ")}
              {manual && selected && (
                <button className="link" onClick={() => chooseModel(selected)}>
                  恢复探测值
                </button>
              )}
            </div>
            <p className="note">
              保存后，翻译和提问会向此地址发送相关论文片段和近期对话。密钥以明文保存在本机私有文件中，不包含在文献库备份里。
            </p>
      </div>
      {err && (
        <div className="error" role="alert">
          {err}
        </div>
      )}
      {test && <p className="info">{test}</p>}
      <div className="row end modelActions">
        <button
          className="border"
          onClick={() => save(true)}
          disabled={busy || loading}
        >
          {busy ? <LoaderCircle className="spin" /> : <Plug />}保存并测试
        </button>
        <button
          className="primary"
          onClick={() => save()}
          disabled={busy || loading}
        >
          保存设置
        </button>
      </div>
    </div>
  );
}
