import { useEffect, useRef, useState } from "react";
import { ListChecks, Pause, Play } from "lucide-react";
import { api, fail, Modal, modelHint, modelTarget, useDesk } from "./core";
import "./jobs.css";

const labels = {
  queued: "排队中", running: "处理中", stopping: "正在停止",
  stopped: "已停止", failed: "处理失败", done: "已完成",
};
const action = {translate: "全文翻译", scan: "整篇公式识别", typeset: "AI 公式排版"};
type Kind = keyof typeof action;
type Job = {
  id: string; doc: string; pid: string; part: string; title: string; label?: string; filename?: string;
  model: string; state: keyof typeof labels; kind: Kind;
  total: number; done: number; error: string;
};
const live = (j: Job) => ["queued", "running", "stopping"].includes(j.state);

export function useJobs(doc?: string) {
  const { cfg, toast } = useDesk();
  const [jobs, setJobs] = useState<Job[]>([]);
  const [open, show] = useState(false);
  const [revision, setRevision] = useState(0);
  const [warning, warn] = useState("");
  const sending = useRef(false);
  function refresh() { setRevision(v => v+1) }
  useEffect(() => {
    let cancelled = false;
    let timer = 0;
    async function poll() {
      let delay = 12000;
      try {
        const next = await api<Job[]>("jobs");
        if (cancelled) return;
        setJobs(next); warn("");
        if (next.some(live)) delay = 1100;
      } catch (e) {
        if (!cancelled) warn(fail(e));
      } finally {
        if (!cancelled) timer = window.setTimeout(poll, delay);
      }
    }
    poll();
    return () => { cancelled = true; clearTimeout(timer) };
  }, [revision, open, doc]);

  async function submit(id: string, kind: Kind, description: string, equation?: number) {
    if (sending.current) return;
    if (!cfg.configured) return toast(modelHint(cfg));
    const content = kind === "typeset"
      ? "只使用公式文字与位置，不发送图片。结果嵌入正文，标为待校对。"
      : kind === "scan" ? "逐页发送未识别的整页图像，结果标为待校对。" : "只处理未译段落，保留现有中文。";
    const remote = `\n发送至 ${cfg.base}，可能产生费用。${cfg.base.startsWith("http:") ? "当前连接为 HTTP 明文。" : ""}`;
    if (!confirm(`${action[kind]} · ${description}\n${cfg.active}\n${content}${remote}\n关闭浏览器后任务仍会继续，确认加入队列？`)) return;
    sending.current = true;
    try {
      await api("jobs", {doc:id, kind, equation, ...modelTarget(cfg)});
      toast(`${action[kind]}已加入后台任务`);
    } catch (e) { toast(fail(e)); warn(fail(e)) }
    finally { sending.current = false; refresh() }
  }
  async function stop(job: Job) {
    try { await api(`jobs/${job.id}/stop`, {}); refresh() }
    catch (e) { toast(fail(e)); warn(fail(e)) }
  }
  const current = (kind: Kind) => jobs.find(j => j.doc === doc && j.kind === kind);
  const active = jobs.filter(live);
  return {jobs, active, current, submit, stop, open, show, warning, refresh};
}

export function JobButton({queue, onOpen}: {queue: ReturnType<typeof useJobs>; onOpen?: (pid:string, doc:string)=>void}) {
  const { read } = useDesk();
  const {jobs,active,show,open,warning} = queue;
  return <>
    <button title="后台任务" className="jobButton" onClick={()=>show(true)}>
      <ListChecks />{active.length > 0 && <span>{active.length}</span>}
    </button>
    {open && <Modal title="后台任务" close={()=>show(false)}>
      <div className="stack jobList">
        <p className="info">关闭浏览器后本机服务会继续处理。停止时先完成当前段落或页面，重启服务后可手动续跑。</p>
        {warning && <p role="alert" className="error">{warning}</p>}
        {!jobs.length && <p className="empty">暂无任务。在阅读器中选择 AI 翻译或整篇公式识别。</p>}
        {jobs.map(job => <section className="jobRow" key={job.id}>
          <div className="row space"><strong>{action[job.kind]} · {job.part.startsWith('supp') ? '补充材料' : job.part === 'abstract' ? '摘要' : job.part.startsWith('version:') ? '正文版本' : '正文'}</strong>
            <span className={'tag '+(job.state==='done'?'green':'')}>{labels[job.state]}</span></div>
          <p>{job.title}</p>
          {(job.label || job.filename) && <small>{job.label || job.filename}</small>}
          <progress value={job.done} max={job.total} aria-label={action[job.kind]}/>
          <div className="row space"><small>{job.done} / {job.total} {job.kind==='scan'?'页':job.kind==='typeset'?'条':'段'} · {job.model}</small></div>
          {job.error && <div className="error">{job.error}</div>}
          {job.kind === 'typeset' && !live(job) && job.state !== 'done' && <small>回到正文可单独重试，或在「更多操作」补排剩余公式。</small>}
          <div className="row wrap jobActions">
            <button className="link" onClick={()=>{
              show(false);
              if (onOpen) onOpen(job.pid, job.doc);
              else read(job.pid, job.doc);
            }}>打开文献</button>
            {live(job) ? <button className="border" disabled={job.state==='stopping'} onClick={()=>queue.stop(job)}><Pause />停止</button> : job.state !== 'done' && job.kind !== 'typeset' &&
              <button className="border" onClick={()=>queue.submit(job.doc,job.kind,job.title)}><Play />继续处理</button>}
          </div>
        </section>)}
      </div>
    </Modal>}
  </>;
}
