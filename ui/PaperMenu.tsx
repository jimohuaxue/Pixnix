import { useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  ArrowUpRight, FilePlus2, FolderInput, Folders, MoreHorizontal,
  PanelRight, Paperclip, PenLine, Quote, Tags, Trash2,
} from "lucide-react";
import { type Paper, useDesk } from "./core";

export type RowAction = "move" | "tags" | "projects";

export default function PaperMenu({ paper, details, organize, remove }: {
  paper: Paper;
  details: () => void;
  organize: (action: RowAction) => void;
  remove: () => void;
}) {
  const { pop } = useDesk();
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const id = useId();
  const main = paper.docs.find(d => d.part === "main");

  useLayoutEffect(() => {
    if (!open) return;
    const button = trigger.current!, panel = menu.current!;
    const rect = button.getBoundingClientRect();
    const above = rect.top - 12, below = innerHeight - rect.bottom - 12;
    const flip = panel.offsetHeight > below && above > below;
    panel.style.maxHeight = `${Math.max(above, below)}px`;
    panel.style.top = `${flip ? rect.top - panel.offsetHeight - 4 : rect.bottom + 4}px`;
    panel.style.left = `${Math.max(8, Math.min(rect.right, innerWidth - 8) - panel.offsetWidth)}px`;
    panel.querySelector<HTMLElement>('[role="menuitem"]')?.focus({ preventScroll: true });

    function outside(e: Event) {
      if (!panel.contains(e.target as Node) && !button.contains(e.target as Node)) setOpen(false);
    }
    function close() { setOpen(false); }
    document.addEventListener("pointerdown", outside, true);
    document.addEventListener("focusin", outside);
    document.addEventListener("scroll", outside, true);
    window.addEventListener("resize", close);
    return () => {
      document.removeEventListener("pointerdown", outside, true);
      document.removeEventListener("focusin", outside);
      document.removeEventListener("scroll", outside, true);
      window.removeEventListener("resize", close);
    };
  }, [open]);

  function dismiss() {
    setOpen(false);
    trigger.current?.focus({ preventScroll: true });
  }

  return <>
    <button ref={trigger} title="更多操作" aria-label={`更多操作：${paper.title}`}
      aria-haspopup="menu" aria-expanded={open} aria-controls={open ? id : undefined}
      onClick={() => setOpen(!open)}>
      <MoreHorizontal />
    </button>
    {open && createPortal(
      <div ref={menu} id={id} className="paperMenu scroll" role="menu" aria-label={paper.title}
        onClick={e => {
          e.stopPropagation();
          if ((e.target as Element).closest('[role="menuitem"]')) dismiss();
        }}
        onKeyDown={e => {
          if (e.key === "Tab") { dismiss(); return; }
          if (e.key === "Escape") {
            e.preventDefault();
            e.stopPropagation();
            dismiss();
            return;
          }
          if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) return;
          e.preventDefault();
          const items = Array.from(e.currentTarget.querySelectorAll<HTMLElement>('[role="menuitem"]'));
          const index = items.indexOf(document.activeElement as HTMLElement);
          const next = e.key === "Home" ? 0 : e.key === "End" ? items.length - 1 :
            (index + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
          items[next].focus();
        }}>
        <button role="menuitem" tabIndex={-1} onClick={details}><PanelRight />文献详情</button>
        <button role="menuitem" tabIndex={-1} onClick={() => pop({ kind: "meta", paper })}><PenLine />编辑题录</button>
        <button role="menuitem" tabIndex={-1} onClick={() => organize("move")}><FolderInput />移动到分类</button>
        <button role="menuitem" tabIndex={-1} onClick={() => organize("tags")}><Tags />管理标签</button>
        <button role="menuitem" tabIndex={-1} onClick={() => organize("projects")}><Folders />管理项目</button>
        <hr />
        <button role="menuitem" tabIndex={-1} onClick={() => pop({ kind: "attach", part: main ? "version" : "main", paper })}>
          <FilePlus2 />{main ? "添加正文版本" : "添加原文"}
        </button>
        <button role="menuitem" tabIndex={-1} onClick={() => pop({ kind: "attach", part: "supp", paper })}><Paperclip />添加补充材料</button>
        <button role="menuitem" tabIndex={-1} onClick={() => pop({ kind: "cite", ids: [paper.id] })}><Quote />引用与导出</button>
        {main?.filename && <a className="button" role="menuitem" tabIndex={-1} href={`/api/docs/${main.id}/file`} target="_blank" rel="noreferrer">
          <ArrowUpRight />打开原始文件
        </a>}
        <hr />
        <button role="menuitem" tabIndex={-1} className="danger" onClick={remove}><Trash2 />移至回收站</button>
      </div>, document.body,
    )}
  </>;
}
