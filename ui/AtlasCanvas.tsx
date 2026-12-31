import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Maximize, Minus, Plus, RotateCcw } from "lucide-react";
import type { Paper } from "./core";
import { kinds, main, pair, touches, type Link } from "./paperGraph";

type Point = { x:number; y:number };
type Camera = Point & { k:number };
type Drag = Point & { pointer:number; id?:string; start:Point; moved:boolean };

// A bounded, deterministic layout. Settle once, so dragging, selecting and reading
// never make the rest of the diagram drift. Work in graph units, not screen px.
function layout(ids:string[], links:Link[]) {
  const positions = ids.map((_,i) => ({x:Math.cos(i*2.4)*62*Math.sqrt(i), y:Math.sin(i*2.4)*62*Math.sqrt(i)}));
  const springs = links.map(l=>[ids.indexOf(l.a),ids.indexOf(l.b)]);
  for (let step=0; step<160; step++) {
    const forces = positions.map(p=>({x:-p.x*.018,y:-p.y*.025}));
    function push(i:number,j:number,spring:boolean) {
      const a=positions[i], b=positions[j], dx=b.x-a.x, dy=b.y-a.y;
      const d=Math.max(.1,Math.hypot(dx,dy));
      const f = spring ? (d-117)*.065 : -Math.min(65, 2400/(d*d) + Math.max(0,96-d)*.24);
      forces[i].x += dx/d*f; forces[j].x -= dx/d*f;
      forces[i].y += dy/d*f; forces[j].y -= dy/d*f;
    }
    for (let i=0;i<ids.length;i++) for (let j=i+1;j<ids.length;j++) push(i,j,false);
    for (const [i,j] of springs) push(i,j,true);
    positions.forEach((p,i)=>{
      const f=forces[i], k=Math.min(.7, 12/Math.max(1,Math.hypot(f.x,f.y)))*(1-step/165);
      p.x += k*f.x; p.y += k*f.y;
    });
  }
  return new Map(ids.map((id,i)=>[id,positions[i]]));
}
function short(p:Paper) {
  const author = (p.authors||"").split(/[;；]/)[0].trim();
  const name = author.includes(",") ? author.split(",")[0] : author.split(/\s+/).at(-1);
  return [name || p.title.split(" ").slice(0,2).join(" "),p.year].filter(Boolean).join(" · ");
}

export default function AtlasCanvas({papers,links,focus,selected,path,onNode,onEdge}: {
  papers:Paper[]; links:Link[]; focus:string; selected:string; path:string[];
  onNode:(id:string)=>void; onEdge:(e:Link)=>void;
}) {
  const board=useRef<SVGSVGElement>(null), drag=useRef<Drag | null>(null);
  const [size,resize]=useState({w:800,h:580});
  const [camera,setCamera]=useState<Camera>({x:0,y:0,k:1});
  const [over,hover]=useState("");
  const [moved,move]=useState(new Map<string,Point>());
  const structure=JSON.stringify([papers.map(p=>p.id),links.map(l=>l.key)]);
  const base=useMemo(()=>layout(papers.map(p=>p.id),links),[structure]);
  const at=(id:string)=>moved.get(id) || base.get(id)!;
  useLayoutEffect(()=>{
    const el=board.current!;
    const observer=new ResizeObserver(()=>{
      const w=el.clientWidth,h=el.clientHeight;
      if (w && h) resize(prev=>prev.w===w && prev.h===h ? prev : {w,h});
    });
    observer.observe(el);
    return ()=>observer.disconnect();
  },[]);
  function fit(reset=false) {
    if (!papers.length) return;
    const pts=papers.map(p=>reset ? base.get(p.id)! : at(p.id));
    const xs=pts.map(p=>p.x), ys=pts.map(p=>p.y);
    const l=Math.min(...xs), r=Math.max(...xs), t=Math.min(...ys), b=Math.max(...ys);
    const k=Math.max(.12,Math.min(1.65, (size.w-(size.w<450?54:118))/Math.max(1,r-l), (size.h-108)/Math.max(1,b-t)));
    setCamera({k,x:size.w/2-(l+r)*k/2,y:size.h/2-8-(t+b)*k/2});
    if (reset) move(new Map());
  }
  useLayoutEffect(()=>fit(true),[base]);
  useLayoutEffect(()=>fit(),[size]);
  useEffect(()=>{
    if (!focus || !base.has(focus)) return;
    const p=at(focus);
    setCamera(c=>{
      const x=p.x*c.k+c.x,y=p.y*c.k+c.y;
      return x<34 || y<34 || x>size.w-34 || y>size.h-34 ? {...c,x:size.w/2-p.x*c.k,y:size.h/2-p.y*c.k} : c;
    });
  },[focus]);
  function zoom(factor:number, x=size.w/2, y=size.h/2) {
    setCamera(c=>{
      const k=Math.min(6,Math.max(.12,c.k*factor));
      return {k,x:x+(c.x-x)*k/c.k,y:y+(c.y-y)*k/c.k};
    });
  }
  useEffect(()=>{
    const el=board.current!;
    function wheel(e:WheelEvent) {
      e.preventDefault();
      const r=el.getBoundingClientRect();
      zoom(Math.exp(-Math.sign(e.deltaY)*.19),e.clientX-r.left,e.clientY-r.top);
    }
    el.addEventListener("wheel",wheel,{passive:false});
    return ()=>el.removeEventListener("wheel",wheel);
  },[]);
  const {x,y,k}=camera;
  const degree=new Map<string,number>();
  for (const e of links) for (const id of [e.a,e.b]) degree.set(id,(degree.get(id)||0)+1);
  const radius=(id:string)=>Math.min(17,6+Math.sqrt(degree.get(id)||0)*2)*(size.w<450 && k<.7 ? .74 : 1);
  const route=new Set(path.slice(1).map((id,i)=>pair(path[i],id)));
  const neighbors=new Set(links.filter(e=>touches(e,over || focus)).flatMap(e=>[e.a,e.b]));
  const chosen=links.find(l=>l.key===selected);
  const highlight=(id:string)=>chosen ? touches(chosen,id) : route.size ? path.includes(id) : id===(over||focus);
  const occupied:Point[]=[];
  const labels=new Map<string,{text:string;offset:number}>();
  for (const p of [...papers].sort((a,b)=>Number(highlight(b.id))-Number(highlight(a.id)) || radius(b.id)-radius(a.id))) {
    const point=at(p.id), r=radius(p.id);
    const offset=[r+17,-r-9].find(d=>{
      const pos={x:point.x*k,y:point.y*k+d-5};
      return !occupied.some(o=>Math.abs(pos.x-o.x)<112 && Math.abs(pos.y-o.y)<18) &&
        !papers.some(q=>q.id!==p.id && Math.abs(pos.x-at(q.id).x*k)<56 && Math.abs(pos.y-at(q.id).y*k)<radius(q.id)+9);
    });
    if (!offset && (!highlight(p.id) || size.w<450)) continue;
    occupied.push({x:point.x*k,y:point.y*k+(offset||r+17)-5});
    const s=short(p);
    labels.set(p.id,{text:s.length>16 ? s.slice(0,14)+"…" : s,offset:offset||r+17});
  }
  const tip=papers.find(p=>p.id===over);
  return <div className="atlasFrame">
    <svg ref={board} aria-label="论文关系画布" className="atlasBoard"
      onPointerDown={e=>{
        if (e.button!==0 || !e.isPrimary) return;
        const el=e.target as Element;
        if (el.closest(".atlasEdge")) return;
        const id=el.closest(".atlasNode")?.getAttribute("data-id") || undefined;
        el.setPointerCapture(e.pointerId);
        drag.current={pointer:e.pointerId,id,x:e.clientX,y:e.clientY,start:id?at(id):camera,moved:false};
      }}
      onPointerMove={e=>{
        const d=drag.current;
        if (!d || d.pointer!==e.pointerId) return;
        const dx=e.clientX-d.x,dy=e.clientY-d.y;
        if (!d.moved && Math.hypot(dx,dy)<3) return;
        d.moved=true; hover("");
        if (d.id) move(new Map(moved).set(d.id,{x:d.start.x+dx/k,y:d.start.y+dy/k}));
        else setCamera({x:d.start.x+dx,y:d.start.y+dy,k});
      }}
      onPointerUp={e=>{
        const d=drag.current;
        if (d?.pointer!==e.pointerId) return;
        drag.current=null;
        if (d.id && !d.moved) { hover(""); onNode(d.id); }
      }}
      onLostPointerCapture={()=>{drag.current=null;}} onPointerCancel={()=>{drag.current=null;}}>
      <defs><marker id="atlasArrow" markerWidth="9" markerHeight="8" refX="8" refY="4" orient="auto-start-reverse" markerUnits="userSpaceOnUse">
        <path d="M0 0 L9 4 L0 8 Z" fill="var(--link)"/></marker></defs>
      <g className="atlasScene" transform={`translate(${x} ${y})`}>
        {links.map(e=>{
          const a=at(e.a),b=at(e.b),len=Math.hypot(b.x-a.x,b.y-a.y)||1;
          const ux=(b.x-a.x)/len,uy=(b.y-a.y)/len;
          const directed=e.kind==="cite",hot=selected===e.key || (!selected && !route.size && touches(e,over||focus));
          const coords={x1:a.x*k+ux*(radius(e.a)+3),y1:a.y*k+uy*(radius(e.a)+3),x2:b.x*k-ux*(radius(e.b)+3),y2:b.y*k-uy*(radius(e.b)+3)};
          return <g key={e.key} className={`atlasEdge ${hot?"hot":""} ${selected===e.key?"chosen":""} ${route.has(e.key)?"onPath":""}`} data-pair={e.key}
            data-kind={e.kind} onClick={()=>onEdge(e)}>
            <title>{kinds[e.kind]} · 点击查看依据</title>
            <line {...coords} className="atlasStroke" markerEnd={directed?"url(#atlasArrow)":undefined}
              markerStart={directed && e.refs.length>1 ? "url(#atlasArrow)":undefined}/>
            <line {...coords} className="atlasHit"/>
          </g>;
        })}
        {papers.map(p=>{
          const id=p.id,pt=at(id),r=radius(id);
          return <g key={id} className={`atlasNode ${highlight(id)?"picked":""} ${main(p)?"full":""} ${neighbors.has(id)?"near":""}`}
            transform={`translate(${pt.x*k} ${pt.y*k})`} tabIndex={0} role="button" aria-label={p.title} data-id={id}
            onPointerEnter={()=>{if (!drag.current) hover(id);}} onPointerLeave={()=>hover("")}
            onKeyDown={e=>{if (e.key==="Enter" || e.key===" ") { e.preventDefault(); onNode(id); }}}>
            <circle className="halo" r={r+5}/><circle className="disc" r={r}/>
            {labels.has(id) && <text y={labels.get(id)!.offset} textAnchor="middle">{labels.get(id)!.text}</text>}
          </g>;
        })}
      </g>
    </svg>
    {tip && <div className="atlasTip">{tip.title}</div>}
    <div className="atlasZoom row">
      <button aria-label="缩小地图" onClick={()=>zoom(.8)}><Minus/></button>
      <button title="适应画布" aria-label="适应画布" onClick={()=>fit()}><Maximize/></button>
      <button aria-label="放大地图" onClick={()=>zoom(1.25)}><Plus/></button>
      <button title="重排节点" aria-label="重排节点" onClick={()=>fit(true)}><RotateCcw/></button>
    </div>
  </div>;
}
