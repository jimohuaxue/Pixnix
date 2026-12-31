import { useState } from "react";
import { publicationTypes, type Paper } from "./core";
import { metric } from "./Journal";
import "./metadata.css";

export function safeUrl(value: string) {
  if (!/^https?:\/\/[^\s/\\]/i.test(value)) return;
  try {
    const url = new URL(value);
    if (!url.username && !url.password) return url.href;
  } catch {
    // Keep malformed imported URLs visible as plain text.
  }
}

function Authors({ value }: { value: string }) {
  const [expanded, setExpanded] = useState(false);
  const names = value
    .split(/[;；]/)
    .map((s) => s.trim())
    .filter(Boolean);
  const preview = names.slice(0, 3).join("; ");
  if (names.length <= 3 && preview.length <= 90) return value || "—";
  return (
    <>
      {expanded ? value : `${Array.from(preview).slice(0, 90).join("")}…`}
      <button
        type="button"
        className="link"
        aria-expanded={expanded}
        onClick={() => setExpanded(!expanded)}
      >
        {expanded
          ? "收起"
          : names.length > 3
            ? `展开全部 ${names.length} 位作者`
            : "展开"}
      </button>
    </>
  );
}

export default function MetadataDetails({ paper }: { paper: Paper }) {
  const url = safeUrl(paper.url);
  const impact = metric(paper);
  const source = safeUrl(impact.source);
  const added = Number.isFinite(paper.created)
    ? new Date(paper.created * 1000).toLocaleDateString("zh-CN", {
        year: "numeric",
        month: "long",
        day: "numeric",
      })
    : "—";
  return (
    <dl className="metadataDetails">
      <dt>文献类型</dt>
      <dd>{publicationTypes[paper.itemType] || "期刊论文"}</dd>
      {paper.citeKey && <><dt>引用键</dt><dd>{paper.citeKey}</dd></>}
      {paper.publisher && <><dt>出版机构</dt><dd>{paper.publisher}</dd></>}
      {paper.eprint && <><dt>预印本</dt><dd>{paper.archive} {paper.eprint}</dd></>}
      <dt>作者</dt>
      <dd>
        <Authors key={paper.id} value={paper.authors} />
      </dd>
      <dt>出版物</dt>
      <dd>{paper.journal || "—"}</dd>
      <dt>发表日期</dt>
      <dd>{paper.published || paper.year || "—"}</dd>
      <dt>卷次</dt>
      <dd>{paper.volume || "—"}</dd>
      <dt>期刊号</dt>
      <dd>{paper.issue || "—"}</dd>
      <dt>页码</dt>
      <dd>{paper.pages || "—"}</dd>
      <dt>影响因子</dt>
      <dd>
        {impact.factor || "—"}
        {impact.factor && <small>（{impact.year || "年份未填"} · {paper.impactFactor ? "手动" : "期刊目录"}）</small>}
        {impact.factor && impact.source && <div>{source ? <a href={source} target="_blank" rel="noreferrer">IF 来源</a> : impact.source}</div>}
      </dd>
      <dt>DOI</dt>
      <dd>
        {paper.doi ? (
          <a
            href={
              "https://doi.org/" +
              paper.doi.split("/").map(encodeURIComponent).join("/")
            }
            target="_blank"
            rel="noopener noreferrer"
          >
            {paper.doi}
          </a>
        ) : (
          "—"
        )}
      </dd>
      <dt>网址</dt>
      <dd>
        {url ? (
          <a href={url} target="_blank" rel="noopener noreferrer">
            {paper.url}
          </a>
        ) : (
          paper.url || "—"
        )}
      </dd>
      <dt>添加日期</dt>
      <dd>{added}</dd>
    </dl>
  );
}
