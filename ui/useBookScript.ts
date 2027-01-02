import { useEffect, useMemo, useState } from "react";
import type { ConverterFunction } from "opencc-js";
import type { Block, Mark } from "./core";

export const scripts = { original: "原文", simplified: "简体", traditional: "繁體" };
type Script = keyof typeof scripts;
const original = (text: string) => text;
const converters: Partial<Record<Script, ConverterFunction>> = { original };

// Keep dictionaries out of the startup bundle. They are local Vite chunks.
async function load(script: Script) {
  return converters[script] ??= script === "simplified"
    ? (await import("opencc-js/t2cn")).Converter({from:"t", to:"cn"})
    : (await import("opencc-js/cn2t")).Converter({from:"cn", to:"t"});
}

// The s2t/t2s dictionaries preserve code point counts, but not necessarily
// UTF-16 offsets. Map the whole paragraph, not the quote in isolation: 发 can
// become either 發 or 髮 depending on the surrounding words.
function offset(from: string, to: string, at: number) {
  if (!/[\uD800-\uDBFF]/.test(from + to)) return at;
  let i = 0, j = 0;
  while (i < at && j < to.length) {
    i += from.codePointAt(i)! > 0xffff ? 2 : 1;
    j += to.codePointAt(j)! > 0xffff ? 2 : 1;
  }
  return j;
}

export function projectMark(mark: Mark, from: string, to: string): Mark | undefined {
  if (from === to) return mark;
  if (from.slice(mark.start,mark.end) !== mark.quote) return;
  const start = offset(from,to,mark.start), end = offset(from,to,mark.end);
  return {...mark, start, end, quote:to.slice(start,end)};
}

export function useBookScript(did: string, comic: boolean) {
  const key = "book-script:" + did;
  const [requested, choose] = useState<Script>(() => {
    const saved = !comic && localStorage.getItem(key);
    return saved === "simplified" || saved === "traditional" ? saved : "original";
  });
  const [script, setScript] = useState<Script>("original");
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (comic) return;
    let active = true;
    setFailed(false);
    load(requested).then(() => {
      if (!active) return;
      setScript(requested);
      if (requested === "original") localStorage.removeItem(key);
      else localStorage.setItem(key,requested);
    }, () => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [key, comic, requested]);

  const convert = converters[script]!;
  const display = useMemo(() => {
    // Convert on first display or search, not every time the user turns a page.
    const cache = new WeakMap<Block, string>();
    return (block: Block) => {
      const text = block.en || block.label;
      if (convert === original) return text;
      let result = cache.get(block);
      if (result === undefined) {
        result = convert(text);
        cache.set(block,result);
      }
      return result;
    };
  }, [convert]);
  return {script, choose, convert, display, failed, loading: !failed && requested !== script};
}
