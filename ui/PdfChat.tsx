import { useEffect, useRef, useState } from 'react';
import { ArrowUp, ArrowUpRight, Copy, CornerUpLeft, PanelRightClose, Settings2, Sparkles, Trash2, X } from 'lucide-react';
import { api, Busy, fail, modelHint, modelTarget, useDesk, type Chat, type Doc, type Mark, type Paper } from './core';
import { Text } from './Text';
import type { Clip, Destination } from './PdfPages';

type Jump = (doc:string, dest:Destination)=>void;
const kinds = {paper:'本篇', page:'当前页', image:'页面图像', selection:'选中文字'};

export function PdfTurn({turn:t, jump}: {turn:Chat; jump:Jump}) {
  const {toast} = useDesk();
  const sources = t.pdfSources || [];
  const to = (page:number, snippet?:string) => jump(t.doc, {page, snippet, region:t.region});
  const pieces = t.answer.split(/(\[第\s*\d+\s*页(?:\|[^\]\n]{1,160})?\])/g);
  return <div className="turn pdfTurn">
    {t.quote && <button className="quoteline" onClick={()=>to(t.page!,t.quote)}><CornerUpLeft/><span className="truncate">{t.quote}</span></button>}
    <div className="question">{t.question}</div>
    <div className="answer">{pieces.map((part,i)=>{
      const match = /^\[第\s*(\d+)\s*页(?:\|(.+))?\]$/.exec(part);
      if (!match) return <Text key={i} value={part}/>;
      const s = sources.find(s=>s.page===Number(match[1]));
      if (!s) return <small key={i}>〔页码未核实〕</small>;
      const snippet = match[2] || (t.scope==='selection' ? t.quote : '');
      return <button key={i} className="tag" title={snippet || `回到第 ${s.page} 页`} onClick={()=>to(s.page,snippet)}>第 {s.page} 页</button>;
    })}</div>
    <div className="row wrap tight note">
      <small className="grow truncate" title={t.model}>{t.model} · {t.scope && kinds[t.scope]}{t.partial && ' · 部分原文'}</small>
      <button title="复制回答" onClick={()=>navigator.clipboard.writeText(t.answer).then(()=>toast('已复制回答'))}><Copy className="small"/></button>
    </div>
    <details className="sourcePages"><summary>本轮提供给模型的页面 · {sources.length}</summary>
      <div className="row tight wrap">{sources.map(s=><button key={s.page} className="tag" title={s.snippet} onClick={()=>to(s.page, t.scope==='selection' ? t.quote : '')}>第 {s.page} 页</button>)}</div>
    </details>
  </div>;
}

export default function PdfChat({paper, doc, page, quote, clip, clear, update, jump, close, visible}: {
  paper:Paper; doc:Doc; page:number; quote:Mark|null; clip?:Clip; clear:()=>void;
  update:(turn?:Chat)=>void; jump:Jump; close:()=>void; visible:boolean;
}) {
  const {cfg, toast, pop} = useDesk();
  const [scope, choose] = useState<'paper'|'page'|'image'>('paper');
  const [question, set] = useState(''), [pending, wait] = useState(''), [error, warn] = useState('');
  const input = useRef<HTMLTextAreaElement>(null), log = useRef<HTMLDivElement>(null);
  const chats = paper.chats.filter(t=>t.pdfSources && t.doc===doc.id);
  const mode = clip ? 'image' : quote ? 'selection' : scope;
  const number = clip?.page ?? quote?.pdfPage ?? page;
  const image = mode==='image';
  const description = mode==='paper' ? '本篇 PDF 的文字层（长文选取相关片段）' :
    `第 ${number} 页 · ${clip ? '仅框选图像' : image ? '整页图像' : quote ? '仅选中文字' : '本页文字'}`;
  useEffect(()=>{ if (visible && (quote || clip)) input.current?.focus({preventScroll:true}) },[quote,clip,visible]);
  useEffect(()=>{ if (log.current) log.current.scrollTop=log.current.scrollHeight },[pending, chats.length,visible]);
  const current = useRef({quote,clip});
  const alive = useRef(true);
  useEffect(()=>{alive.current=true;return ()=>{alive.current=false}},[]);
  current.current={quote,clip};
  async function send() {
    const text = question.trim();
    if (!text || pending) return;
    if (!cfg.configured) return warn(modelHint(cfg));
    if (!confirm(`发送至 ${cfg.active} · ${cfg.base}\n${description}、问题${mode==='paper'||mode==='page'?'及同范围近期问答':''}。可能产生费用。${cfg.base.startsWith('http:')?'当前连接为 HTTP 明文。':''}\n确认发送？`)) return;
    wait(text); warn(''); set('');
    try {
      const turn=await api<Chat>('ask-pdf',{doc:doc.id,page:number,question:text,scope:mode,
        quote:quote?.quote,region:clip?.region,...modelTarget(cfg)});
      update(turn);
      if (alive.current && current.current.quote===quote && current.current.clip===clip) clear();
    } catch(e) {set(text);warn(fail(e))} finally {wait('')}
  }
  async function erase(){
    if (!confirm('清空这篇论文所有附件的全部对话（包括双语视图）？')) return;
    try {await api('papers/'+paper.id+'/chats',undefined,'DELETE');update()} catch(e){toast(fail(e))}
  }
  const ideas = clip || image ? ['解释图中各部分的关系','逐步解释这个公式'] : quote ?
    ['翻译这段原文','解释选文中的专业术语'] : mode==='page' ? ['讲解这一页','这页的公式有哪些前提？'] :
    ['这篇论文解决了什么问题？','梳理研究方法和主要结论','有哪些局限和适用条件？'];
  return <section className="companion" aria-label="PDF 伴读" hidden={!visible}>
    <div className="row companionHead"><Sparkles/><b>PDF 伴读</b><span className="grow"/>
      <button title="清空对话" onClick={erase} disabled={!paper.chats.length || !!pending}><Trash2/></button>
      <button title="收起伴读" onClick={close}><PanelRightClose/></button>
    </div>
    <div className="transcript scroll grow" ref={log}>
      {!chats.length && !pending && <div className="chatempty">
        <b>{quote?'围绕选文提问':clip?'围绕框选区域提问':'想从哪里开始？'}</b>
        <p className="note">直接提问，或在 PDF 上选中文字。点击回答中的页码可回到原文。</p>
        {ideas.map(q=><button key={q} onClick={()=>{set(q);input.current?.focus()}}>{q}<ArrowUpRight className="small" aria-hidden="true"/></button>)}
      </div>}
      {chats.map(t=><PdfTurn key={t.id} turn={t} jump={jump}/>)}
      {pending && <><div className="question">{pending}</div><Busy text="正在阅读 PDF…"/></>}
      {error && <div className="error" role="alert">{error}</div>}
    </div>
    <div className="companionInput">
      <div className="composer">
        <textarea ref={input} rows={2} maxLength={4000} placeholder={quote?'围绕选中内容提问…':clip?'询问框选的图或公式…':'就这篇 PDF 提问…'}
          value={question} disabled={!!pending} onChange={e=>set(e.target.value)} onKeyDown={e=>{
            if (e.key==='Enter' && !e.shiftKey && !e.nativeEvent.isComposing){e.preventDefault();send()}
          }}/>
        <div className="row scopeRow">
          {quote || clip ? <div className="row tight quotechip grow"><span className="grow truncate" title={quote?.quote}>第 {number} 页 · {clip?'框选图像':quote?.quote}</span>
            {clip && <button className="link" aria-label="保存框选为证据卡" title="保存框选为证据卡"
              onClick={()=>pop({kind:'evidence',evidence:{pid:paper.id,doc:doc.id,page:clip.page,
                region:clip.region,side:'en',block:'',quote:''}})}>存证据</button>}
            <button title="移除选区" onClick={clear}><X/></button></div> :
            <select aria-label="提问范围" value={scope} onChange={e=>{choose(e.target.value as typeof scope);warn('')}}>
              <option value="paper">本篇 PDF</option><option value="page">第 {page} 页</option><option value="image">本页图像</option>
            </select>}
          <button className="modelChoice grow" onClick={()=>pop({kind:'settings'})} title={cfg.active}><span className="truncate">{cfg.active}</span><Settings2 className="small"/></button>
          <button className="primary send" title="发送" disabled={!question.trim()||!!pending} onClick={send}><ArrowUp/></button>
        </div>
      </div>
      <small>{image?'仅视觉模型支持图片。':mode==='paper'?'读取本篇文字，长文选取相关片段。':description}{cfg.configured?'发送前确认。':modelHint(cfg)}</small>
    </div>
  </section>;
}
