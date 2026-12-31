import { useEffect, useState } from "react";
import { Save, Trash2 } from "lucide-react";
import { api, fail } from "./core";

export type Plan = {
  id: string; name: string; ids: string[]; metrics: string[]; method: string;
  template: boolean; rev: number; missing: number;
};

export default function ComparisonPlans({ current, ids, metrics, method, apply }: {
  current?: Plan; ids: string[]; metrics: string[]; method: string; apply: (plan?: Plan) => void;
}) {
  const [plans, setPlans] = useState<Plan[]>([]), [name, setName] = useState("");
  const [open, toggle] = useState(false), [busy, wait] = useState(false), [error, warn] = useState("");
  useEffect(() => {
    let active = true;
    api<Plan[]>("comparisons").then(data => { if (active) setPlans(data); })
      .catch(e => { if (active) warn(fail(e)); });
    return () => { active = false; };
  }, []);
  async function save(kind: "update" | "table" | "template") {
    if (!name.trim() || !metrics.length || busy) return;
    wait(true); warn("");
    const fields = { name: name.trim(), metrics, method };
    try {
      const next = kind === "update" && current
        ? await api<Plan>(`comparisons/${current.id}`, { ...fields, rev: current.rev }, "PATCH")
        : await api<Plan>("comparisons", { ...fields, ids: kind === "template" ? [] : ids, template: kind === "template" });
      setPlans(prev => [next, ...prev.filter(p => p.id !== next.id)]);
      apply(next); toggle(false);
    } catch (e) { warn(fail(e)); }
    finally { wait(false); }
  }
  async function remove() {
    if (!current || !confirm(`删除方案「${current.name}」？不会删除论文或证据卡。`)) return;
    wait(true); warn("");
    try {
      await api(`comparisons/${current.id}?rev=${current.rev}`, undefined, "DELETE");
      setPlans(prev => prev.filter(p => p.id !== current.id));
      apply(); toggle(false);
    } catch (e) { warn(fail(e)); }
    finally { wait(false); }
  }
  return <div className="comparisonPlans">
    <div className="row wrap tight">
      <select className="grow" aria-label="载入方案" disabled={busy} value={current?.id || ""}
        onChange={e => { apply(plans.find(p => p.id === e.target.value)); toggle(false); warn(""); }}>
        <option value="">当前范围 · 自动列</option>
        {plans.map(p => <option key={p.id} value={p.id}>{p.template ? "模板" : "对比表"} · {p.name}</option>)}
      </select>
      <button className="border" disabled={busy || !metrics.length} onClick={() => {
        setName(current?.name || ""); toggle(!open); warn("");
      }}><Save/>保存方案</button>
      {current && <button title="删除方案" disabled={busy} onClick={remove}><Trash2/></button>}
    </div>
    {!!current?.missing && <p className="note">{current.missing} 篇在回收站，恢复后会重新显示。</p>}
    {open && <div className="planFields">
      <p className="note">对比表固定当前文献和列，数据随证据卡更新。模板只保留指标列和研究方式。搜索词不保存。</p>
      <div className="row wrap tight">
        <input className="grow" aria-label="方案名称" placeholder="方案名称，例如 MZI 器件" maxLength={100} value={name} onChange={e => setName(e.target.value)}/>
        {current && <button className="primary" disabled={busy || !name.trim()} onClick={() => save("update")}>更新当前方案</button>}
        <button className="border" disabled={busy || !name.trim() || !ids.length} onClick={() => save("table")}>另存对比表</button>
        <button className="border" disabled={busy || !name.trim()} onClick={() => save("template")}>另存指标模板</button>
      </div>
    </div>}
    {error && <p className="error" role="alert">{error}</p>}
  </div>;
}
