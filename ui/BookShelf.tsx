import { useState } from "react";
import { Book, BookOpen, FolderInput, Star } from "lucide-react";
import { api, bookDoc, fail, Modal, onShelf, useDesk, type Paper } from "./core";
import PaperMenu, { type RowAction } from "./PaperMenu";
import "./book-shelf.css";

export function BookCover({ did, title, authors }: {did: string; title: string; authors: string}) {
  const [failed, setFailed] = useState(false);
  const hue = Array.from(title).reduce((sum, c) => sum + c.charCodeAt(0), 0) % 360;
  return <span className="bookCover" style={{backgroundColor: `hsl(${hue} 26% 32%)`}}>
    {!failed ? <img loading="lazy" src={`/api/docs/${did}/book-cover`} alt="" onError={() => setFailed(true)} /> :
      <span className="bookJacket"><BookOpen/><b>{title}</b><small>{authors.split(";")[0]}</small></span>}
  </span>;
}

export function bookFolders(books: Paper[]) {
  return [...new Set(books.filter(onShelf).map(b => b.bookCollection || "").filter(Boolean))].sort((a,b) => a.localeCompare(b));
}

export function BookMove({ items, close }: { items: Paper[]; close: (folder?: string) => void }) {
  const { papers, refresh } = useDesk();
  const [value, set] = useState(items.length === 1 ? items[0].bookCollection || "" : "");
  const [busy, wait] = useState(false);
  const [error, warn] = useState("");
  return <Modal title={`移动书籍 · ${items.length} 本`} close={() => !busy && close()}>
    <form className="stack" onSubmit={async e => {
      e.preventDefault();
      if (busy) return;
      wait(true);
      try {
        const folder = value.trim().split("/").map(v => v.trim()).join("/");
        await api("organize", { ids:items.map(b => b.id), bookCollection:folder });
        await refresh();
        close(folder);
      } catch (e) { warn(fail(e)); } finally { wait(false); }
    }}>
      <label className="field">书籍分类
        <input autoFocus aria-label="书籍分类" list="move-book-folders" placeholder="输入新分类，留空移回未分类" value={value} onChange={e=>set(e.target.value)} />
      </label>
      <datalist id="move-book-folders">{bookFolders(papers).map(f=><option key={f}>{f}</option>)}</datalist>
      <div className="row wrap tight">{bookFolders(papers).map(f => <button type="button" className="tag" key={f} onClick={()=>set(f)}>{f}</button>)}</div>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="row end"><button type="button" disabled={busy} onClick={()=>close()}>取消</button>
        <button className="primary" disabled={busy}>应用</button></div>
    </form>
  </Modal>;
}

export function BookFilters({ books, active, choose }: {
  books: Paper[]; active: string; choose: (filter: string) => void;
}) {
  const groups = bookFolders(books);
  return <>
    <h4>我的书架</h4>
    <button className={active === "电子书" ? "active" : ""} onClick={()=>choose("电子书")}><Book/>全部书籍<small>{books.length}</small></button>
    <button className={active === "books:reading" ? "active" : ""} onClick={()=>choose("books:reading")}><BookOpen/>正在读<small>{books.filter(p=>p.status === "在读").length}</small></button>
    <button className={active === "books:stars" ? "active" : ""} onClick={()=>choose("books:stars")}><Star/>收藏的书<small>{books.filter(p=>p.favorite).length}</small></button>
    <h4>书籍分类</h4>
    {["", ...groups].map(folder => <button key={folder} aria-label={`分类 ${folder || "未分类"}`} title={folder || "未分类"}
      className={active === "books:/"+folder ? "active" : ""} onClick={()=>choose("books:/"+folder)}>
      <FolderInput/><span className="truncate">{folder || "未分类"}</span><small>{books.filter(p=>(p.bookCollection || "")===folder).length}</small>
    </button>)}
    <p className="note">点书名旁的「···」移动到分类，也可以勾选多本一起整理。</p>
  </>;
}

function progress(did: string) {
  const n = Number(localStorage.getItem("book-progress:" + did));
  return n > 0 && n <= 100 ? `${n}%` : "";
}

export function BookGrid({ books, checked, toggle, details, organize, remove }: {
  books: Paper[]; checked: Set<string>; toggle: (p: Paper) => void; details: (p: Paper) => void;
  organize: (p: Paper, action: RowAction) => void; remove: (p: Paper) => void;
}) {
  const { read, edit, toast, prefs } = useDesk();
  return <div className="bookGrid scroll grow" role="region" aria-label="封面书架">
    {books.map(p => {
      const doc = bookDoc(p)!;
      return <article key={p.id} className={"bookTile"+(checked.has(p.id)?" checked":"")}>
        <button className="openBook" aria-label={`阅读 ${p.title}`} title={p.title} onClick={()=>read(p.id, doc.id)}>
          <BookCover key={doc.id} title={p.title} authors={p.authors} did={doc.id}/>
          <b>{p.title}</b>
        </button>
        <input type="checkbox" aria-label={`选择 ${p.title}`} checked={checked.has(p.id)} onChange={()=>toggle(p)} />
        <div className="row tight">
          <small className="truncate grow">{p.status === "已读" ? p.status : (prefs.resume && progress(doc.id)) || p.status} · {doc.filename.split(".").pop()?.toUpperCase()}</small>
          <button title="星标" aria-pressed={p.favorite} onClick={()=>edit(p,{favorite:!p.favorite}).catch(e=>toast(fail(e)))}><Star className={p.favorite ? "starred" : ""}/></button>
          <PaperMenu paper={p} details={()=>details(p)} organize={action=>organize(p,action)} remove={()=>remove(p)}/>
        </div>
      </article>;
    })}
  </div>;
}
