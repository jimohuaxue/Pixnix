import { useEffect, useRef, useState, type PointerEvent } from 'react';
import { Copy, ScanLine, Trash2, X } from 'lucide-react';
import { api, fail, useDesk } from './core';
import Split from './Split';
import { Text } from './Text';
import './vision.css';

type Box=[number,number,number,number];
type Draft={page:number;model:string;text:string;region:Box;id?:string;previous?:string};
export type Saved=Draft & {id:string;review?:number};
const whole:Box=[0,0,1,1];
const path=(doc:string)=>`docs/${doc}/formulas`;

type Review = {draft?: Draft; busy?: string; problem?: string};

// Keep unsaved edits and late replies on their own page for this reader session.
export function useReview(doc: string | undefined, page: number) {
  const [pages, setPages] = useState<Record<string, Review>>({});
  const key = `${doc}:${page}`;
  function update(change: Review) {
    setPages(prev => ({...prev, [key]: {...prev[key], ...change}}));
  }
  return {
    ...pages[key],
    edit: (draft?: Draft) => update({draft}),
    work: (busy: string) => update({busy}),
    warn: (problem: string) => update({problem}),
  };
}

export function useFormulas(doc?:string, completed?:string){
 const [book, setBook]=useState<{id:string;items:Saved[]}>();
 const [version,refresh]=useState(0);
 const {toast}=useDesk();
 useEffect(()=>{
   if(!doc)return;
   let cancelled=false;
   api<Saved[]>(path(doc)).then(items=>{if(!cancelled)setBook({id:doc,items})}).catch(e=>{if(!cancelled)toast(fail(e))});
   return ()=>{cancelled=true};
 },[doc,version,completed]);
 const items=book&&book.id===doc?book.items:[];
 return {items,reload:()=>refresh(v=>v+1)};
}
export function CopyButton({text}:{text:string}){
 const {toast}=useDesk();
 return <button className="mini" onClick={async()=>{try{await navigator.clipboard.writeText(text);toast('已复制 LaTeX')}catch{toast('复制失败，请在源码框内手动复制')}}}><Copy/> 复制 LaTeX</button>
}
export function PageMath({items,open}:{items:Saved[];open:()=>void}){
 if(!items.length)return null;
 return <section className="pageMath">
  <div className="row space"><b>第 {items[0].page} 页 · {items.some(item=>item.review)?"公式待校对":"已保存公式"}</b><button className="link" onClick={open}>查看公式原页</button></div>
  {items.map(item=><div key={item.id}><div className="mathResult"><Text value={item.text}/></div><CopyButton text={item.text}/></div>)}
 </section>
}
function point(e:PointerEvent<HTMLDivElement>){
 const rect=e.currentTarget.getBoundingClientRect();
 const limit=(x:number)=>Math.max(0,Math.min(1,x));
 return [limit((e.clientX-rect.left)/rect.width),limit((e.clientY-rect.top)/rect.height)] as const;
}
function rectangle(start:readonly [number,number],end:readonly [number,number]):Box{
 const [x,y]=start,[a,b]=end;
 return [Math.min(x,a),Math.min(y,b),Math.max(x,a),Math.max(y,b)];
}
export function Vision({doc,page,items,reload,close,go,review,scanAll,progress}:{scanAll:()=>void;progress?:string;doc:string;page:number;items:Saved[];reload:()=>void;close:()=>void;go:(page:number)=>void;review:ReturnType<typeof useReview>}){
 const {cfg,toast,pop}=useDesk();
 const {draft,edit,problem,warn,busy,work}=review;
 const [selection,setBox]=useState<Box>();
 const box=draft?.region ?? selection;
 const [ready,loaded]=useState(false);
 const [drawing,draw]=useState(false);
 const [touch,allowTouch]=useState(false);
 const origin=useRef<ReturnType<typeof point>|undefined>(undefined);
 const sheet=useRef<HTMLDivElement>(null);
 const saved=items.filter(i=>i.page===page);
 const others=Array.from(new Set(items.map(i=>i.page))).filter(p=>p!==page);
 const fixed=!!busy||!!draft;
 const selectable=ready&&!fixed;
 function finish(e:PointerEvent<HTMLDivElement>){
   if(!origin.current)return;
   const region=rectangle(origin.current,point(e));
   origin.current=undefined;draw(false);
   if(region[2]-region[0]<.01||region[3]-region[1]<.01){setBox(undefined);warn('选区太小，请重新框选。');return}
   setBox(region);warn('');
 }
 async function scan(){
   const region=box||whole;
   const question=`将第 ${page} 页的${box?'框选区域':'整页图像'}发送给 ${cfg.model}？\n${cfg.base}\n${cfg.base.startsWith('http:')?'当前为 HTTP 明文连接。\n':''}请确认文献可发送，此操作可能产生模型费用。`;
   if(!confirm(question))return;
   work('识别中…');warn('');
   try{
     const result=await api<Pick<Draft,'model'|'text'>>('vision',{doc,page,model:cfg.model,base:cfg.base,region});
     edit({...result,region,page});
   }catch(e){warn(fail(e))}finally{work('')}
 }
 async function save(){
   if(!draft)return;
   work('保存中…');warn('');
   try{
     if (draft.id) await api(`${path(doc)}/${draft.id}`, {text:draft.text,previous:draft.previous}, 'PATCH');
     else await api(path(doc),draft);
     reload();edit(undefined);setBox(undefined);toast('已保存到第 '+page+' 页');
   }
   catch(e){warn(fail(e))}finally{work('')}
 }
 async function remove(item:Saved){
   if(!confirm('删除这组已保存的公式？原 PDF 保持不变。'))return;
   work('删除中…');
   try{await api(path(doc)+'/'+item.id,undefined,'DELETE');reload();setBox(undefined)}catch(e){warn(fail(e))}finally{work('')}
 }
 return <div className="visionWork">
  <div className="visionPage scroll grow">
   <div ref={sheet} className={'visionSheet'+(selectable?' selectable':'')+(touch?' touchCrop':'')}
     onPointerDown={e=>{
       if(!selectable||!e.isPrimary||e.button!==0||(e.pointerType==='touch'&&!touch))return;
       e.preventDefault();e.currentTarget.setPointerCapture(e.pointerId);origin.current=point(e);draw(true);setBox(undefined);warn('');
     }}
     onPointerMove={e=>{if(e.isPrimary&&origin.current)setBox(rectangle(origin.current,point(e)))}}
     onPointerUp={e=>{if(e.isPrimary)finish(e)}}
     onLostPointerCapture={()=>{if(origin.current){origin.current=undefined;draw(false);setBox(undefined)}}}>
     <img draggable={false} className="pdfpage" src={`/api/docs/${doc}/page/${page}`} alt={`第 ${page} 页`} onLoad={()=>loaded(true)} onError={()=>warn('页面加载失败，请重新打开 PDF。')}/>
     {box&&<div className="visionBox" style={{left:box[0]*100+'%',top:box[1]*100+'%',width:(box[2]-box[0])*100+'%',height:(box[3]-box[1])*100+'%'}}/>}
   </div>
  </div>
  <Split name="vision"/>
  <aside className="visionPanel scroll" aria-label="公式校对">
    <div className="row space"><h3 className="row"><ScanLine/>公式识别</h3><button title="关闭公式识别" onClick={close}><X/></button></div>
    {!draft&&<>
      <p>在原页拖动框选公式，或直接识别整页。请核对符号、上下标和编号后再保存。</p>
      <div className="row wrap">
        <button className="touchChoice border" disabled={fixed} aria-pressed={touch} onClick={()=>allowTouch(!touch)}>{touch?'切换滚动':'触摸框选'}</button>
        {box&&<button className="border" disabled={fixed} onClick={()=>setBox(undefined)}>清除选区</button>}
        {cfg.configured?<button className="primary" disabled={fixed||!ready||drawing} onClick={scan}>{busy||(box?'识别选区':'识别本页')}</button>:<button className="border" onClick={()=>pop({kind:'settings'})}>配置 API</button>}
      </div>
      {cfg.configured && <button className="link" disabled={fixed} onClick={scanAll}>{progress ? `整篇识别中 · ${progress}` : '整篇识别公式'}</button>}
      <small>{cfg.configured?`${cfg.model} · 确认后发送${box?'选区':'整页'}图像`:'需配置支持图片输入的 API 模型。'}</small>
    </>}
    {draft&&<div className="visionDraft">
      <b>核对结果 · 第 {page} 页</b>
      <div className="mathResult"><Text value={draft.text}/></div>
      <label>公式源码<textarea value={draft.text} maxLength={32000} spellCheck={false} disabled={!!busy} onChange={e=>edit({...draft,text:e.target.value})}/></label>
      <small>每条公式放在一对 $$ 之间。翻页保留草稿，刷新或离开论文前请保存。</small>
      <div className="row wrap"><button className="primary" onClick={save} disabled={!!busy||!draft.text.trim()}>{busy||'保存公式'}</button><CopyButton text={draft.text}/><button disabled={!!busy} onClick={()=>{edit(undefined);warn('')}}>舍弃</button></div>
    </div>}
    {problem&&<p className="visionError" role="alert">{problem}</p>}
    <div className="visionList"><b>本页已保存 · {saved.length} 组</b>
      {saved.map(item=><article className="visionSaved" key={item.id}>
       {!!item.review && <span className="tag">AI 识别 · 待校对</span>}
       <div className="mathResult"><Text value={item.text}/></div>
       <details><summary>LaTeX · {item.model}</summary><pre>{item.text}</pre></details>
       <div className="row wrap"><CopyButton text={item.text}/>
         <button className="mini" disabled={fixed} onClick={()=>{setBox(item.region);sheet.current?.parentElement?.scrollTo({top:Math.max(0,sheet.current.clientHeight*item.region[1]-40)})}}>定位原图</button>
         <button className="mini link" disabled={fixed} onClick={e=>{
           edit({...item,previous:item.text});warn('');
           e.currentTarget.closest('.visionPanel')?.scrollTo({top:0});
         }}>校对公式</button>
         <button title="删除公式" disabled={fixed} onClick={()=>remove(item)}><Trash2/></button></div>
      </article>)}
      {!!others.length&&<div className="row wrap"><small>其他页</small>{others.map(p=><button key={p} className="mini border" onClick={()=>go(p)}>第 {p} 页</button>)}</div>}
    </div>
  </aside>
 </div>
}
