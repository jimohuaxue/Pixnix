import { memo, Fragment, type ReactNode } from "react";
import katex from "katex";
import type { Mark, Block } from "./core";

export function raw(range: Range) {
  const frag = range.cloneContents();
  frag
    .querySelectorAll<HTMLElement>("[data-formula]")
    .forEach((el) => el.replaceWith(el.dataset.formula!));
  return frag.textContent || "";
}
export function selection() {
  const sel = window.getSelection();
  if (!sel?.rangeCount || sel.isCollapsed) return;
  const r = sel.getRangeAt(0),
    base = r.commonAncestorContainer,
    root = (
      base instanceof Element ? base : base.parentElement
    )?.closest<HTMLElement>("[data-side]");
  if (!root || !root.dataset.id) return;
  const prior = r.cloneRange();
  prior.selectNodeContents(root);
  prior.setEnd(r.startContainer, r.startOffset);
  const chosen = raw(r),
    quote = chosen.trim(),
    start =
      Number(root.dataset.offset || 0) +
      raw(prior).length +
      chosen.indexOf(quote);
  if (!quote) return;
  const rect = r.getBoundingClientRect();
  return {
    mark: {
      block: root.dataset.id,
      side: root.dataset.side as "en" | "zh",
      quote,
      start,
      end: start + quote.length,
      color: "gold",
      text: "",
    },
    x: rect.left + rect.width / 2,
    y: rect.top > 90 ? rect.top - 57 : rect.bottom + 7,
  };
}
export type MathSpan = { at: number; original: string; latex: string };
const Formula = memo(function Formula({ src, original = src }: { src: string; original?: string }) {
  const display = src.startsWith("$$") || src.startsWith("\\["),
    skip = display || src.startsWith("\\(") ? 2 : 1;
  try {
    const html = katex.renderToString(src.slice(skip, -skip), {
      strict: "ignore",
      trust: false,
      displayMode: display,
      throwOnError: true,
      maxSize: 20,
      maxExpand: 700,
      output: "html",
    });
    return (
      <span
        data-formula={original}
        data-latex={src}
        className={display ? "formula displayFormula" : "formula"}
        title={src}
        dangerouslySetInnerHTML={{ __html: html }}
      />
    );
  } catch {
    return <span className="tex-fallback" data-formula={original}>{src}</span>;
  }
});
export const Text = memo(function Text({
  value,
  marks = [],
  refs = [],
  linkSources = false,
  math,
  jump,
  edit,
  offset = 0,
  q = "",
}: {
  value: string;
  marks?: Mark[];
  refs?: Block[];
  linkSources?: boolean;
  math?: MathSpan[];
  jump?: (id: string) => void;
  edit?: (n: Mark) => void;
  offset?: number;
  q?: string;
}) {
  if (math?.length) {
    const fragments: ReactNode[] = [];
    let cursor = 0;
    const prose = (end: number) => {
      if (end > cursor) fragments.push(
        <Text key={"p" + cursor} value={value.slice(cursor, end)} offset={offset + cursor}
          marks={marks} refs={refs} linkSources={linkSources} jump={jump} edit={edit} q={q} />,
      );
    };
    for (const { at, original, latex } of math) {
      if (at < cursor || !value.startsWith(original, at)) continue;
      prose(at);
      if (latex) fragments.push(<Formula key={"f" + at} src={latex} original={original} />);
      else fragments.push(<span key={"s" + at} data-formula={original} hidden />);
      cursor = at + original.length;
    }
    prose(value.length);
    return <>{fragments}</>;
  }
  if (!value) return null;
  const ranges = marks.flatMap((n) => {
    const start = Math.max(0, n.start - offset);
    const end = Math.min(value.length, n.end - offset);
    const at = offset + start - n.start;
    return n.quote &&
      start < end &&
      value.slice(start, end) === n.quote.slice(at, at + end - start)
      ? [{ start, end, n }]
      : [];
  });
  if (q) {
    const lower = value.toLowerCase(),
      term = q.toLowerCase();
    let start = lower.indexOf(term);
    while (start >= 0) {
      ranges.push({ start, end: start + q.length, n: null! });
      start = lower.indexOf(term, start + q.length);
    }
  }
  const wrap = (el: ReactNode, at: number, end: number) => {
    const hit = ranges.find((x) => x.start < end && x.end > at);
    return hit ? (
      <mark
        key={at}
        className={hit.n?.color || "hit"}
        title={hit.n?.text || ""}
        onClick={() => hit.n && edit?.(hit.n)}
      >
        {el}
      </mark>
    ) : (
      <Fragment key={at}>{el}</Fragment>
    );
  };
  const nodes: ReactNode[] = [];
  function plain(start: number, end: number) {
    const cuts = new Set<number>([start, end]);
    for (const r of ranges) {
      if (r.start > start && r.start < end) cuts.add(r.start);
      if (r.end > start && r.end < end) cuts.add(r.end);
    }
    const points = Array.from(cuts).sort((a, b) => a - b);
    points
      .slice(1)
      .forEach((v, i) =>
        nodes.push(wrap(value.slice(points[i], v), points[i], v)),
      );
  }
  let cursor = 0;
  for (const match of value.matchAll(
    /\$\$[\s\S]+?\$\$|\$[^$\n]+?\$|\\\[[\s\S]+?\\\]|\\\(.+?\\\)|\[\d+(?:\s*[,–-]\s*\d+)*\]|https?:\/\/[^\s<>"“”]+/g,
  )) {
    const at = match.index!,
      src = match[0];
    const external = src.startsWith("http");
    if (external && !linkSources) continue;
    plain(cursor, at);
    cursor = at + src.length;
    const ref = src.startsWith("[") ? refs[parseInt(src.slice(1)) - 1] : null;
    nodes.push(
      wrap(
        external ? (
          <a href={src} rel="noreferrer" target="_blank">
            {src}
          </a>
        ) : ref ? (
          <a
            className="cite"
            href={"#b-" + ref.id}
            onClick={(e) => {
              e.preventDefault();
              jump?.(ref.id);
            }}
            title={ref.en}
          >
            {src}
          </a>
        ) : src.startsWith("[") ? (
          src
        ) : (
          <Formula src={src} />
        ),
        at,
        cursor,
      ),
    );
  }
  plain(cursor, value.length);
  return <>{nodes}</>;
});
