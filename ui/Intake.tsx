import { useEffect, useRef, useState } from "react";
import { Check, FileText, LoaderCircle, UploadCloud, X } from "lucide-react";
import { api, fail, Modal, useDesk, type Paper, type Suggestion } from "./core";
import IntakeCover from "./IntakeCover";
import "./intake.css";

type Props = { papers: Paper[]; close: () => void; finish: (last: string) => void };
type Target = Pick<Paper, "id" | "title" | "authors" | "doi" | "year">;
type Candidate = Target & {
  reason: string;
  hasMain: boolean;
  trashed: boolean;
  exactFile: boolean;
  strong: boolean;
  conflict: boolean;
};
type Preview = Pick<Paper, "title" | "authors" | "doi"> & {
  digest: string;
  pages: number;
  candidates: Candidate[];
};
type Item = {
  key: number;
  file: File;
  preview?: Preview;
  target?: Target;
  error?: string;
  saved?: string;
};

export function doi(value = "") {
  let key = value.trim().replace(/^doi:\s*/i, "");
  const resolver = /^(?:https?:\/\/)?(?:dx\.)?doi\.org\//i;
  if (resolver.test(key)) {
    try {
      key = decodeURIComponent(key.replace(resolver, "").split(/[?#]/)[0]);
    } catch {
      return "";
    }
  }
  return /^10\.\d{4,9}\/[^\s\x00-\x1f\x7f]+$/.test(key) ? key.toLowerCase() : "";
}

function mismatch(pdf: Preview, p: Target) {
  return pdf.doi && p.doi && doi(pdf.doi) !== doi(p.doi);
}
function sameDoi(pdf: Preview, p: Target) {
  const key = doi(pdf.doi);
  return !!key && key === doi(p.doi);
}
function warning(pdf: Preview, p: Candidate) {
  return [
    p.exactFile && "库中已有相同文件",
    p.trashed && "在回收站中，请先恢复",
    p.hasMain && "已有全文，不会覆盖",
    (p.conflict || mismatch(pdf, p)) && "DOI 冲突",
  ].filter(Boolean).join(" · ");
}
function recommended(pdf: Preview) {
  const [p] = pdf.candidates;
  return pdf.candidates.length === 1 && p.strong && !warning(pdf, p) ? p : undefined;
}
function metadata(p: Target | Preview) {
  return ["year" in p && p.year, p.authors || "作者不详", p.doi || "无 DOI"].filter(Boolean).join(" · ");
}

function Review({ pdf, target, choose, papers, busy }: {
  pdf: Preview; target?: Target; choose: (p?: Target) => void; papers: Map<string, Paper>; busy: boolean;
}) {
  const [search, setSearch] = useState("");
  const manual = target && !pdf.candidates.some(p => p.id === target.id);
  const owner = pdf.candidates.find(p => sameDoi(pdf, p));
  const locked = pdf.candidates.some(p => p.exactFile) || !!(owner && warning(pdf, owner));
  const query = search.trim().toLowerCase();
  const options = query ? Array.from(papers.values()).filter(p => !mismatch(pdf, p) &&
    !pdf.candidates.some(c => c.id === p.id) &&
    [p.title, p.authors, p.doi].join(" ").toLowerCase().includes(query)) : [];
  function option(p: Target, reason: string, warn = "") {
    const selected = target?.id === p.id;
    const differences = [p.title !== pdf.title && "标题", p.authors !== pdf.authors && "作者",
      doi(p.doi) !== doi(pdf.doi) && "DOI"].filter(Boolean);
    return <div className={"row intakeChoice" + (selected ? " picked" : "")} key={p.id}>
      <div className="grow">
        <div className="row wrap tight"><b className="link">{reason}</b>
          {warn && <span className="error">{warn}</span>}
          {!!differences.length && <small>{differences.join("、")}与 PDF 不同</small>}
        </div>
        <strong>{p.title}</strong>
        <p className="note">{metadata(p)}</p>
      </div>
      {!locked && !warn && (!owner || p === owner) && <button className={selected ? "active" : "border"}
        aria-pressed={selected} disabled={busy} onClick={() => { choose(selected ? undefined : p); setSearch(""); }}>
        {selected ? <><Check />已选</> : "选择"}
      </button>}
    </div>;
  }
  return <>
    <div><strong>{pdf.title}</strong><p className="note">{metadata(pdf)}</p></div>
    {pdf.candidates.map(p => option(p, (p.strong ? "高置信 · " : "") + p.reason, warning(pdf, p) ||
      (!papers.has(p.id) ? "题录已不可用或已有全文" : "")))}
    {!pdf.candidates.length && !manual && <p className="note">未找到匹配题录，可{papers.size ? "手动选择或" : ""}新建文献。</p>}
    {manual && option(target, "手动匹配")}
    {!locked && !owner && !target && !!papers.size && <details>
      <summary>手动选择缺少全文的题录</summary>
      <input type="search" aria-label="查找题录" placeholder="输入标题、作者或 DOI" value={search}
        disabled={busy} onChange={e => setSearch(e.target.value)} />
      {options.slice(0, 10).map(p => option(p, "库中题录"))}
      {options.length > 10 && <p className="note">仅显示前 10 篇，请输入更具体的关键词。</p>}
      {query && !options.length && <p className="note">没有其他可附加的题录，已排除 DOI 冲突项。</p>}
    </details>}
  </>;
}

export default function Intake({ files, collection, tags, project, papers, close, finish }: Props & {
  files: File[]; collection: string; tags: string[]; project?: string;
}) {
  const { refresh, toast, projects } = useDesk();
  const [items, setItems] = useState<Item[]>(() => files.map((file, key) => ({ file, key })));
  const sequence = useRef(files.length);
  const [over, drag] = useState(false);
  const [saving, save] = useState<File>();
  const [cover, setCover] = useState<number>();
  const picker = useRef<HTMLInputElement>(null);
  const last = useRef("");
  const pending = items.find(x => !x.preview && !x.error);
  const busy = !!pending || !!saving;
  const done = items.filter(x => x.saved);
  const available = new Map(papers.filter(p => !p.docs.some(d => d.part === "main")).map(p => [p.id, p]));
  for (const row of done) available.delete(row.saved!);
  const leave = () => { if (!saving) last.current ? finish(last.current) : close(); };
  function update(item: Item, patch: Partial<Item>) {
    setItems(rows => rows.map(x => x === item ? { ...x, ...patch } : x));
  }
  // One pending row at a time, including files added while another is being parsed.
  useEffect(() => {
    if (!pending) return;
    const data = new FormData();
    data.append("file", pending.file);
    if (!/\.pdf$/i.test(pending.file.name)) {
      update(pending, { error: "这里只接收 PDF 文件。" });
      return;
    }
    api<Preview>("intake/preview", data)
      .then(preview => update(pending, { preview, target: recommended(preview) }))
      .catch(e => update(pending, { error: fail(e) }));
  }, [pending]);
  function add(list: FileList | null) {
    if (!list?.length || saving) return;
    const next = Array.from(list, file => ({ file, key: sequence.current++ }));
    setItems(rows => [...rows, ...next]);
  }
  const digestCounts = new Map<string, number>(), targetCounts = new Map<string, number>();
  for (const { preview, target } of items) {
    if (preview) digestCounts.set(preview.digest, (digestCounts.get(preview.digest) || 0) + 1);
    if (target) targetCounts.set(target.id, (targetCounts.get(target.id) || 0) + 1);
  }
  function collision({ preview, target }: Item) {
    if (preview && digestCounts.get(preview.digest)! > 1)
      return "本批次有相同文件，请只保留一份。";
    if (target && targetCounts.get(target.id)! > 1)
      return "多个文件匹配同一题录，请单独确认一份。";
  }
  const safe = items.filter(x => !x.saved && !x.error && x.target && available.has(x.target.id) &&
    x.preview && recommended(x.preview)?.id === x.target.id && !collision(x));
  async function submit(batch: Item[]) {
    if (busy) return;
    let count = 0;
    for (const item of batch) {
      const { file, preview, target } = item;
      save(file);
      const data = new FormData();
      data.append("file", file);
      data.append("digest", preview!.digest);
      if (project) data.append("project", project);
      data.append("action", target ? "attach" : "create");
      if (target) {
        data.append("pid", target.id);
        data.append("expectedDoi", target.doi);
        data.append("expectedTitle", target.title);
      } else {
        data.append("collection", collection);
        for (const tag of tags) data.append("tags", tag);
      }
      try {
        const p = await api<Paper>("intake/confirm", data);
        last.current = p.id;
        update(item, { saved: p.id });
        count++;
      } catch (e) {
        update(item, { error: fail(e) });
      }
    }
    if (done.length + count === items.length) {
      toast(`已入库 ${items.length} 个 PDF`);
      finish(last.current);
    } else {
      await refresh().catch(e => toast(fail(e)));
      save(undefined);
    }
  }
  return <Modal title="智能收件箱" wide close={leave}>
    <div className="intake stack" onDragOver={e => { e.stopPropagation(); e.preventDefault(); drag(true); }}
      onDragLeave={e => { if (!e.currentTarget.contains(e.relatedTarget as Node)) drag(false); }}
      onDrop={e => { e.stopPropagation(); e.preventDefault(); drag(false); add(e.dataTransfer.files); }}>
      {project && <p className="info">确认后加入项目：{projects.find(p => p.id === project)?.name}</p>}
      <button className={`drop ${items.length ? "compact" : ""} ${over ? "over" : ""}`}
        disabled={!!saving} onClick={() => picker.current?.click()}>
        <UploadCloud /><b>{over ? "松开以预览" : "选择 PDF 或拖放到这里"}</b>
        <span>可多选 · 只在本机匹配，确认后才入库</span>
      </button>
      <input type="file" ref={picker} hidden multiple accept=".pdf,application/pdf"
        onChange={e => { add(e.target.files); e.target.value = ""; }} />
      {!!items.length && <>
        <div className="intakeList scroll">
          {items.map(item => {
            const { preview: pdf, file, target, error, saved } = item;
            const blocked = error || (target && !available.has(target.id) && "目标题录已不可用或已有全文。") ||
              (pdf && !pdf.candidates.some(p => p.exactFile) && done.some(x => x.preview?.digest === pdf.digest) && "相同文件已在本批次入库。");
            const note = collision(item);
            const create = pdf && !target && !pdf.candidates.some(p => p.strong || p.exactFile ||
              (!p.conflict && p.title.trim().toLowerCase() === pdf.title.trim().toLowerCase()) || sameDoi(pdf, p));
            return <article key={item.key} className="stack">
              <div className="row"><FileText /><b className="grow">{file.name}</b>
                {saved ? <span className="tag green">已入库</span> : <>
                  {pdf && <small>{pdf.pages} 页</small>}
                  {pdf && <button className="link" aria-expanded={cover === item.key}
                    onClick={() => setCover(cover === item.key ? undefined : item.key)}>
                    {cover === item.key ? "收起首页" : "预览首页"}
                  </button>}
                  {item === pending ? <span className="row muted"><LoaderCircle className="spin" />匹配中</span> :
                    <button disabled={!!saving} aria-label={"移除 " + file.name}
                      onClick={() => setItems(rows => rows.filter(x => x !== item))}><X /></button>}
                </>}
              </div>
              {!saved && pdf && cover === item.key && <IntakeCover file={file} />}
              {!saved && (blocked ? <div className="row wrap">
                <span className="error grow" role="alert">{blocked}</span>
                {/\.pdf$/i.test(file.name) && <button disabled={busy} className="border"
                  onClick={() => update(item, { error: "", preview: undefined, target: undefined })}>重新预览</button>}
              </div> : pdf ? <>
                <Review pdf={pdf} target={target} papers={available} busy={!!saving} choose={target => update(item, { target })} />
                {note && !pdf.candidates.some(p => p.exactFile) && <p className="error">{note}</p>}
                {(target || create) && <div className="row wrap">
                  <small className="grow">{target ? "仅附加全文，保留原题录" :
                    `新建到 ${[collection || "未分类", ...tags.map(t => "#" + t)].join(" · ")}`}</small>
                  <button className={items.length === 1 ? "primary" : "border link"} disabled={busy} onClick={() => submit([item])}>
                    {file === saving ? "正在入库…" : target ? "确认附加" : "确认新建"}
                  </button>
                </div>}
              </> : item !== pending && <small>等待匹配</small>)}
            </article>;
          })}
        </div>
        <div className="row wrap intakeFoot">
          <small className="grow" role="status">共 {items.length} 个文件 · 已入库 {done.length} 个</small>
          <button disabled={!!saving} onClick={leave}>{done.length ? "完成" : "取消"}</button>
          {items.length > 1 && <button className="primary" disabled={busy || !safe.length}
            onClick={() => submit(safe)}>确认附加高置信项（{safe.length}）</button>}
        </div>
      </>}
    </div>
  </Modal>;
}

const labels = {
  authors: "作者", journal: "期刊", year: "年份", volume: "卷次", issue: "期号",
  pages: "页码", published: "发表日期", url: "网址", abstract: "摘要",
};
type Field = keyof typeof labels;
const keys = Object.keys(labels) as Field[];
const limit = 20;
type Lookup = {
  paper: Paper;
  key: string;
  fields?: Suggestion["fields"];
  source?: string;
  excluded?: Field[];
  notice?: string;
  checked?: boolean;
  error?: string;
  saved?: boolean;
};

export function Enrich({ papers, close, finish, suggestions }: Props & { suggestions?: Suggestion[] }) {
  const [rows, setRows] = useState<Lookup[]>(() => {
    if (!suggestions) return papers.map(paper => ({ paper, key: doi(paper.doi) }));
    const byId = new Map(papers.map(p => [p.id, p]));
    const seen = new Set<string>();
    return suggestions.flatMap(({ pid, doi: key, fields, filename }) => {
      const paper = byId.get(pid);
      if (!paper || doi(paper.doi) !== key) return [];
      const checked = !seen.has(pid);
      seen.add(pid);
      return [{ paper, key, fields, source: filename, checked }];
    });
  });
  const [current, setCurrent] = useState("");
  const [saving, save] = useState(false);
  const stop = useRef(false);
  const last = useRef("");
  const waiting = [...new Set(rows.filter(r => r.key && !r.fields && !r.error).map(r => r.key))];
  const selected = rows.filter(r => r.checked && !r.error && !r.saved);
  const busy = !!current || saving;
  useEffect(() => () => { stop.current = true; }, []);
  function leave() {
    if (saving) return;
    stop.current = true;
    last.current ? finish(last.current) : close();
  }
  function update(item: Lookup, patch: Partial<Lookup>) {
    setRows(old => old.map(r => r === item ? { ...r, ...patch } : r));
  }
  async function lookup(batch: string[]) {
    stop.current = false;
    for (const key of batch.slice(0, limit)) {
      if (stop.current) break;
      const group = rows.filter(r => r.key === key && !r.fields && !r.saved);
      if (!group.length) continue;
      const p = group[0].paper;
      setCurrent(key);
      try {
        const results = await api<Partial<Paper>[]>("discover", { query: p.doi });
        const match = results.find(x => doi(x.doi) === key);
        if (!match) throw Error("未找到相同 DOI 的题录");
        for (const r of group) {
          const fields: Suggestion["fields"] = Object.fromEntries(keys.filter(k => !r.paper[k]?.trim() && match[k]?.trim())
            .map(k => [k, match[k]!.trim()]));
          let notice = "";
          if (fields.published && r.paper.year && fields.published.slice(0, 4) !== r.paper.year) {
            notice = "发表日期与已有年份不一致，已跳过日期。";
            delete fields.published;
          }
          if (fields.published === fields.year) delete fields.published;
          update(r, { fields, checked: !!Object.keys(fields).length, notice, error: undefined });
        }
      } catch (e) {
        for (const r of group) update(r, { error: fail(e) });
      }
    }
    setCurrent("");
  }
  async function apply() {
    stop.current = false;
    save(true);
    for (const row of selected) {
      if (stop.current) break;
      const { paper: p } = row;
      const fields = Object.fromEntries(Object.entries(row.fields!).filter(([k]) => !row.excluded?.includes(k as Field)));
      try {
        const result = await api<Paper>("intake/enrich", { pid: p.id, doi: p.doi, fields });
        last.current = result.id;
        update(row, { saved: true, checked: false });
      } catch (e) {
        update(row, { error: fail(e), checked: false });
      }
    }
    save(false);
  }
  function toggleField(row: Lookup, field: Field, include: boolean) {
    const omitted = new Set(row.excluded);
    if (include) omitted.delete(field);
    else omitted.add(field);
    // A full date necessarily supplies the year. Never restore an unchecked year implicitly.
    if (!row.paper.year && row.fields?.published && row.fields.year) {
      if (field === "year" && !include) omitted.add("published");
      if (field === "published" && include) omitted.delete("year");
    }
    update(row, { excluded: [...omitted], checked: omitted.size < Object.keys(row.fields!).length });
  }
  return <Modal title={suggestions ? "本地题录补全" : "批量补全题录"} wide close={leave}>
    <div className="intake stack">
      <p className="info">{suggestions ? "BibTeX / RIS 中有与库内 DOI 相同的记录，不会重复新建。" :
        `点击查询后，逐个向 Crossref 发送 DOI，每批最多 ${limit} 个。不发送 PDF 或笔记。`}
        只显示 DOI 一致且本地缺失的字段，可逐项取消，确认后才写入。</p>
      <div className="intakeList scroll">
        {!rows.length && <p className="empty">题录已变更，请重新导入核对。</p>}
        {rows.map((row, index) => {
          const { paper, key, fields, error, saved } = row;
          const ready = fields && Object.keys(fields).length > 0;
          return <article className="stack" key={index}>
            <div className="row">
              {ready && !saved && !error && <input type="checkbox" aria-label={"补全 " + paper.title}
                checked={row.checked} disabled={busy} onChange={e => update(row, { checked: e.target.checked, excluded: [] })} />}
              <div className="grow"><strong>{paper.title}</strong><p className="note">{paper.doi || "无 DOI"}{row.source && ` · ${row.source}`}</p></div>
              {saved ? <span className="tag green">已补全</span> : !key ? <small>跳过</small> : error ? null :
                !fields ? <small>{key === current ? "查询中…" : "待查询"}</small> :
                <small>{ready ? `新增 ${Object.keys(fields).length} 项` : "无空缺可补"}</small>}
            </div>
            {row.notice && <small>{row.notice}</small>}
            {error && <div className="row"><p className="error grow" role="alert">{error}</p>
              {!fields && !suggestions && <button disabled={busy} onClick={() => lookup([key])}>重试查询</button>}
            </div>}
            {ready && !saved && <dl>{keys.map(k => fields[k] && <div key={k}><dt>
              <label><input type="checkbox" aria-label={"采用" + labels[k]} disabled={busy || !!error}
                checked={!!row.checked && !row.excluded?.includes(k)} onChange={e => toggleField(row, k, e.target.checked)} />{labels[k]}</label>
            </dt><dd>{fields[k]}</dd></div>)}</dl>}
          </article>;
        })}
      </div>
      <div className="row wrap intakeFoot">
        <small className="grow" role="status">已选 {selected.length} 篇{!suggestions && ` · 待查 ${waiting.length} 个 DOI`}</small>
        <button disabled={saving} onClick={leave}>{last.current ? "完成" : "取消"}</button>
        {current ? <button className="border" onClick={() => { stop.current = true; }}>停止后续查询</button> :
          !suggestions && !!waiting.length && <button className="border" disabled={busy} onClick={() => lookup(waiting)}>查询 DOI（{Math.min(waiting.length, limit)}）</button>}
        <button className="primary" disabled={busy || !selected.length} onClick={apply}>
          {saving ? "正在补全…" : `确认补全（${selected.length}）`}
        </button>
      </div>
    </div>
  </Modal>;
}
