import { useState } from "react";
import { Folders, MoreHorizontal, Plus } from "lucide-react";
import { api, fail, Modal, useDesk, type Project } from "./core";

export function ProjectList({ current, choose }: {
  current?: Project;
  choose: (filter: string) => void;
}) {
  const { projects } = useDesk();
  const [editor, edit] = useState<Project | "new">();
  return <>
    <h4 className="row space treeTitle">研究项目
      <button title="新建研究项目" onClick={() => edit("new")}><Plus/></button>
    </h4>
    {projects.map(p => <div key={p.id} className={"treeLine " + (current?.id === p.id ? "current" : "")}>
      <button className="folderName grow" title={`查看项目 ${p.name}`} onClick={() => choose("@" + p.id)}>
        <Folders/><span className="truncate">{p.name}</span><small>{p.ids.length}</small>
      </button>
      <button className="treeAction" title={`管理项目 ${p.name}`} onClick={() => edit(p)}><MoreHorizontal/></button>
    </div>)}
    {!projects.length && <p className="note">同一篇文献可以加入多个项目。</p>}
    {editor && <ProjectEditor project={editor === "new" ? undefined : editor} close={() => edit(undefined)}
      done={id => { edit(undefined); choose(id ? "@" + id : "全部文献"); }}/>}
  </>;
}

function ProjectEditor({ project, close, done }: {
  project?: Project; close: () => void; done: (id: string) => void;
}) {
  const { refresh } = useDesk();
  const [name, setName] = useState(project?.name || "");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function save(remove = false) {
    if (busy) return;
    if (remove && !confirm(`删除项目「${project!.name}」和全部项目关联？文献、附件、笔记与其他项目都会保留。`)) return;
    setBusy(true);
    try {
      let id = "";
      if (project && remove) await api(`projects/${project.id}`, {confirm:project.name}, "DELETE");
      else {
        const result = await api<{id:string}>(project ? `projects/${project.id}` : "projects",
          {name}, project ? "PATCH" : "POST");
        id = result.id;
      }
      await refresh();
      done(id);
    } catch (e) { setError(fail(e)); }
    finally { setBusy(false); }
  }
  return <Modal title={project ? "管理研究项目" : "新建研究项目"} close={() => !busy && close()}>
    <form className="stack" onSubmit={e => { e.preventDefault(); save(); }}>
      <label className="field">项目名称
        <input required maxLength={100} value={name} onChange={e => setName(e.target.value)} placeholder="例如：分束器误差分析"/>
      </label>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="row foot wrap">
        {project && <button className="danger" type="button" disabled={busy} onClick={() => save(true)}>删除项目</button>}
        <span className="grow"/>
        <button type="button" disabled={busy} onClick={close}>取消</button>
        <button className="primary" disabled={busy || !name.trim()}>{project ? "保存名称" : "创建项目"}</button>
      </div>
    </form>
  </Modal>;
}

export function ProjectMembers({ ids, current, close }: {
  ids: string[]; current?: Project; close: (changed: boolean) => void;
}) {
  const { projects, refresh, toast } = useDesk();
  const [key, select] = useState(current?.id || projects[0]?.id || "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const group = projects.find(p => p.id === key);
  const members = new Set(group?.ids);
  const count = ids.filter(id => members.has(id)).length;
  async function change(action: "add" | "remove") {
    if (!group || busy) return;
    setBusy(true);
    try {
      await api(`projects/${group.id}/members`, {ids, action});
      await refresh();
      toast(action === "add" ? `已加入「${group.name}」` : `已从「${group.name}」移出，原文献保留`);
      close(true);
    } catch (e) { setError(fail(e)); }
    finally { setBusy(false); }
  }
  return <Modal title={`管理项目 · ${ids.length} 篇`} close={() => !busy && close(false)}>
    {!projects.length ? <p className="info">请先点左栏「研究项目」旁的加号创建项目。</p> : <div className="stack">
      <label className="field">目标项目
        <select value={key} disabled={busy} onChange={e => select(e.target.value)}>
          {projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
      </label>
      <p className="info">所选文献中已有 {count} 篇在此项目内。只调整项目关联，不会复制或删除文件，也不会改变分类。</p>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="foot row wrap end">
        <button disabled={busy} onClick={() => close(false)}>取消</button>
        <button disabled={busy || !count} onClick={() => change("remove")}>移出项目</button>
        <button className="primary" disabled={busy || count === ids.length} onClick={() => change("add")}>加入项目</button>
      </div>
    </div>}
  </Modal>;
}
