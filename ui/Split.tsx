import { useRef } from "react";
import "./split.css";

// A shared percentage keeps all paragraph pairs aligned without rerendering the paper.
const sizes = {
  categories: ["分类栏宽度", 208, 450],
  detail: ["详情栏宽度", 264, 600],
  outline: ["目录栏宽度", 218, 480],
  languages: ["中英文栏比例", 25, 75],
  notebook: ["笔记编辑区宽度", 28, 72],
  chat: ["对话区高度", 165, 850],
  companion: ["PDF 伴读宽度", 310, 750],
  pdf: ["原版 PDF 高度", 100, 1600],
  vision: ["公式校对区宽度", 265, 680],
} as const;
type Pane = keyof typeof sizes;
const percent = (name: Pane) => name==='languages'||name==='notebook';
const key = (name: Pane) => `pixnix:split:${name}`;
const variable = (name: Pane) => `--pane-${name}`;
const panes=Object.keys(sizes) as Pane[];
function bounded(name:Pane, value:number){
 const [,min,max]=sizes[name];
 return Math.max(min,Math.min(value,max));
}
function apply(name: Pane, value?:number){
 const style=document.documentElement.style;
 if(value===undefined)style.removeProperty(variable(name));
 else style.setProperty(variable(name),bounded(name,value)+(percent(name)?'%':'px'));
}
function store(name: Pane, value?:number){
 apply(name,value);
 try{
   if(value===undefined)localStorage.removeItem(key(name));
   else localStorage.setItem(key(name),String(bounded(name,value)));
 }catch{ /* The current layout still works when storage is unavailable. */ }
}
for(const name of panes){
 try{const v=localStorage.getItem(key(name));if(v!==null&&Number.isFinite(Number(v)))apply(name,Number(v));}catch{break}
}
export function resetPanes(){ for(const name of panes)store(name) }

type Drag={id:number;origin:number;start:number;scale:number;last:number;max:number};
export default function Split({name,tabIndex=0}:{name:Pane;tabIndex?:number}){
 const [label,min,maximum]=sizes[name];
 const horizontal=name==='chat'||name==='pdf';
 const reverse=name==='chat'||name==='detail'||name==='vision'||name==='companion';
 const drag=useRef<Drag | undefined>(undefined);
 function measure(el:HTMLDivElement){
   const parent=el.parentElement!;
   const width=parent.clientWidth;
   if(name==='pdf')return {start:parent.getBoundingClientRect().height,scale:1,max:Math.max(min,parent.parentElement!.clientHeight-125)};
   if(percent(name))return {start:parseFloat(document.documentElement.style.getPropertyValue(variable(name)))||50,scale:100/width,max:maximum};
   const target=horizontal?parent:reverse?el.nextElementSibling!:el.previousElementSibling!;
   const start=target.getBoundingClientRect()[horizontal?'height':'width'];
   const room=horizontal?Math.min(window.innerHeight*.65,690):name==='companion'?width-425:name==='vision'?width-310:name==='outline'?width-660:name==='detail'?width-510-(parent.querySelector('.side')?.clientWidth||0):width-510-(parent.querySelector('.detail')?.clientWidth||0);
   return {start,scale:1,max:Math.max(min,Math.min(maximum,room))}
 }
 function update(el:HTMLDivElement,value:number,max:number){
    const v=bounded(name,Math.min(max,value));
    apply(name,v);
    el.setAttribute('aria-valuenow',String(Math.round(v)));
    return v;
 }
 function reset(el:HTMLDivElement){store(name);el.setAttribute('aria-valuenow',String(Math.round(measure(el).start)))}
 return <div className={'split split-'+name} role="separator" tabIndex={tabIndex} aria-label={label} aria-orientation={horizontal?'horizontal':'vertical'} aria-valuemin={min} aria-valuemax={maximum}
   title={label+' · 拖动调整，双击恢复默认'}
   onFocus={e=>e.currentTarget.setAttribute('aria-valuenow',String(Math.round(measure(e.currentTarget).start)))}
   onDoubleClick={e=>reset(e.currentTarget)}
   onPointerDown={e=>{
     if(e.button!==0||!e.isPrimary)return;
     e.preventDefault();e.stopPropagation();const el=e.currentTarget;
     el.setPointerCapture(e.pointerId);el.focus({preventScroll:true});
     const m=measure(el);
     drag.current={...m,id:e.pointerId,origin:horizontal?e.clientY:e.clientX,last:m.start};
     el.classList.add('resizing');
   }}
   onPointerMove={e=>{
     const d=drag.current;if(!d||d.id!==e.pointerId)return;
     const delta=((horizontal?e.clientY:e.clientX)-d.origin)*(reverse?-1:1);
     d.last=update(e.currentTarget,d.start+delta*d.scale,d.max);
   }}
   onLostPointerCapture={e=>{
     const d=drag.current;if(!d||d.id!==e.pointerId)return;
     if(d.last!==d.start)store(name,d.last);
     drag.current=undefined;e.currentTarget.classList.remove('resizing');
   }}
   onKeyDown={e=>{
     const el=e.currentTarget;
     if(e.key==='Enter'){e.preventDefault();reset(el);return}
     const sign=e.key===(horizontal?'ArrowUp':'ArrowLeft')?-1:e.key===(horizontal?'ArrowDown':'ArrowRight')?1:0;
     if(!sign&&e.key!=='Home'&&e.key!=='End')return;
     e.preventDefault();const m=measure(el);
     const v=e.key==='Home'?min:e.key==='End'?m.max:m.start+sign*(reverse?-1:1)*(e.shiftKey?32:10)*m.scale;
     store(name,update(el,v,m.max));
   }}/>
}
