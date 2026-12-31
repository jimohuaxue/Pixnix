import { useEffect, useRef, useState } from "react";
import { api, fail, type Doc, type Mark } from "./core";

export const highlighted = (m: Mark) => !!m.quote && (!!m.pdfRects?.length || m.end > m.start);

// Each step holds the state in the library and the state to put back. Deleting
// and restoring a mark with POST gives it a new ID, even on the same passage.
type Step = { current?: Mark; restore?: Mark };
type History = { undo: Step[]; redo: Step[] };
type Direction = keyof History;

export function useMarkHistory(
  doc: Doc | undefined,
  update: (id: string, fn: (d: Doc) => Doc) => void,
  done: (message: string) => void,
  error: (message: string) => void,
) {
  const stacks = useRef(new Map<string, History>());
  const locked = useRef(false);
  const [pending, setPending] = useState(false);
  const history = doc && stacks.current.get(doc.id);

  async function apply(id: string, step: Step, message: string, direction?: Direction) {
    if (locked.current) return;
    locked.current = true;
    setPending(true);
    const { current, restore } = step;
    try {
      const path = current ? `notes/${current.id}` : `docs/${id}/notes`;
      const result = await api<Mark>(path, restore, !restore ? "DELETE" : current ? "PATCH" : "POST");
      const next = restore ? result : undefined;
      const stack = stacks.current.get(id) || { undo: [], redo: [] };
      stacks.current.set(id, stack);
      if (direction) stack[direction].pop();
      else stack.redo.length = 0;
      if (!current && restore?.id && next) {
        for (const entry of [...stack.undo, ...stack.redo]) {
          for (const key of ["current", "restore"] as const) {
            const prev = entry[key];
            if (prev?.id === restore.id) entry[key] = { ...prev, id: next.id, created: next.created };
          }
        }
      }
      const target = direction === "undo" ? stack.redo : stack.undo;
      target.push({ current: next, restore: current });
      if (target.length > 50) target.shift();
      update(id, d => ({ ...d, notes: !next ? d.notes.filter(n => n.id !== current?.id)
        : current ? d.notes.map(n => n.id === current.id ? next : n) : [...d.notes, next] }));
      done(message);
    } catch (e) {
      error(fail(e));
    } finally {
      locked.current = false;
      setPending(false);
    }
  }
  function replay(direction: Direction) {
    const step = history?.[direction].at(-1);
    if (doc && step) void apply(doc.id, step, direction === "undo" ? "已撤销" : "已重做", direction);
  }
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (!(e.ctrlKey || e.metaKey) || e.altKey || e.isComposing || e.defaultPrevented) return;
      if (document.querySelector("dialog[open]") || (e.target instanceof HTMLElement &&
          (e.target.isContentEditable || e.target.closest("input, textarea, select, [role=textbox]")))) return;
      const k = e.key.toLowerCase();
      const dir = k === "z" ? (e.shiftKey ? "redo" : "undo") : k === "y" ? "redo" : undefined;
      if (!dir || !history?.[dir].length) return;
      e.preventDefault();
      if (!e.repeat) replay(dir);
    }
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });
  return { apply, pending, replay, canUndo: !!history?.undo.length, canRedo: !!history?.redo.length };
}
