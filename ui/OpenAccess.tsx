import { useEffect, useRef, useState } from "react";
import { ExternalLink, FilePlus2 } from "lucide-react";
import { api, fail, Modal, useDesk, type Paper } from "./core";
import { doi } from "./Intake";
import "./intake.css";

const limit = 20;
type Result = {
  status: "pdf" | "page" | "unavailable";
  pdf: string | null;
  page: string | null;
  publisher: string;
};
type Item = Pick<Paper, "id" | "title" | "doi">;

function Links({ result }: { result: Result }) {
  const { status, pdf, page, publisher } = result;
  return <div className="row wrap small">
    {status === "unavailable" && <small>未找到开放全文</small>}
    {pdf && <a className="row tight" href={pdf} target="_blank" rel="noreferrer">
      开放 PDF · {pdf.split("/")[2]}<ExternalLink />
    </a>}
    {page && page !== publisher && page !== pdf && <a className="row tight" href={page} target="_blank" rel="noreferrer">
      开放全文页<ExternalLink />
    </a>}
    <a className="row tight" href={publisher} target="_blank" rel="noreferrer">
      {page === publisher ? "出版页（开放获取）" : "出版页"}<ExternalLink />
    </a>
  </div>;
}

export default function OpenAccess({ papers, close }: { papers: Paper[]; close: () => void }) {
  const { pop } = useDesk();
  // Snapshot the disclosed DOI list. Never substitute a changed DOI mid-batch.
  const [items] = useState(() => papers.map(p => ({ id: p.id, title: p.title, doi: doi(p.doi) })));
  const [results, setResults] = useState<Record<string, Result | string>>({});
  const [current, setCurrent] = useState("");
  const [stopping, setStopping] = useState(false);
  const stop = useRef(false);
  const picker = useRef<HTMLInputElement>(null);
  const eligible = items.filter(p => p.doi && p.doi.length <= 512);
  const waiting = eligible.filter(p => !results[p.id]);
  const batch = waiting.slice(0, limit);
  const skipped = items.length - eligible.length;
  const done = eligible.length - waiting.length;
  useEffect(() => () => { stop.current = true; }, []);

  function leave() {
    stop.current = true;
    close();
  }
  async function lookup(rows: Item[]) {
    if (current) return;
    stop.current = false;
    setStopping(false);
    for (const { id, doi } of rows) {
      if (stop.current) break;
      setCurrent(id);
      try {
        const result = await api<Result>("open-access", { pid: id, doi });
        setResults(old => ({ ...old, [id]: result }));
      } catch (e) {
        setResults(old => ({ ...old, [id]: fail(e) }));
        break; // Don't keep sending DOIs on service errors or rate limits.
      }
      if (!stop.current && id !== rows.at(-1)?.id) {
        await new Promise(resolve => setTimeout(resolve, 150));
      }
    }
    setCurrent("");
  }

  return <Modal title="查找开放全文" close={leave} wide>
    <div className="intake stack">
      <p className="info">点击查询后，只向 <strong>OpenAlex（api.openalex.org）</strong>逐条发送本批 DOI，每批最多 {limit} 个。
        不发送题名、PDF 或笔记，不自动下载。</p>
      {!!skipped && <p className="note">已跳过 {skipped} 篇缺少有效 DOI 的文献。可先编辑题录，或直接选择本地 PDF。</p>}
      {!!eligible.length && <div className="intakeList scroll">
        {eligible.map(p => {
          const result = results[p.id];
          return <article className="stack" key={p.id}>
            <div className="row">
              <div className="grow"><strong>{p.title}</strong><p className="note">{p.doi}</p></div>
              {p.id === current ? <small>查询中…</small> : !current && !result &&
                <span className={batch.includes(p) ? "tag" : "tag grey"}>{batch.includes(p) ? "本批" : "后续批次"}</span>}
            </div>
            {typeof result === "string" ? <div className="row">
              <p className="error grow" role="alert">{result}</p>
              <button className="link" disabled={!!current} onClick={() => lookup([p])}>重试查询</button>
            </div> : result && <Links result={result} />}
          </article>;
        })}
      </div>}
      <p className="note">链接由 OpenAlex 标注，可能失效或指向其他版本。下载后请选择 PDF，在智能收件箱核对并确认附加。</p>
      <div className="row wrap intakeFoot">
        <small className="grow" role="status">已查 {done} / {eligible.length}{!!batch.length && !current && ` · 本批 ${batch.length} 个 DOI`}</small>
        <input type="file" hidden ref={picker} multiple accept=".pdf,application/pdf" onChange={e => {
          const files = Array.from(e.target.files || []);
          if (!files.length) return;
          leave();
          pop({ kind: "intake", files });
        }} />
        <button className="border" disabled={!!current} onClick={() => picker.current?.click()}><FilePlus2 />选择已下载的 PDF</button>
        {current ? <button className="border" disabled={stopping} onClick={() => { stop.current = true; setStopping(true); }}>
          {stopping ? "本条查完后停止" : "停止后续查询"}
        </button> : !!batch.length && <button className="primary" onClick={() => lookup(batch)}>查询开放全文</button>}
      </div>
    </div>
  </Modal>;
}
