import { useLayoutEffect, useRef, useState, type PointerEvent } from "react";
import { Minus, Plus, Scan, X } from "lucide-react";

const min = 25, max = 600;
const fit = { percent: 100, x: 0, y: 0 };
type Point = { x: number; y: number };

function gesture(points: Map<number, Point>) {
  const [a, b = a] = points.values();
  return {
    x: (a.x + b.x) / 2,
    y: (a.y + b.y) / 2,
    distance: Math.hypot(b.x - a.x, b.y - a.y),
  };
}

function clamp(value: number, extent: number) {
  return Math.sign(value) * Math.min(Math.abs(value), Math.max(0, extent));
}

export default function FigureViewer({ src, close }: { src: string; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const image = useRef<HTMLImageElement>(null);
  const pointers = useRef(new Map<number, Point>());
  const [{ percent, x, y }, setView] = useState(fit);
  const [failed, setFailed] = useState(false);

  // Points are relative to the viewport centre. Keep the same patch of the
  // image under the cursor (or the midpoint between two fingers) while zooming.
  function change(scale: (p: number) => number, from: Point = fit, to = from) {
    const img = image.current, area = stage.current;
    if (!img || !area) return;
    const w = img.offsetWidth, h = img.offsetHeight;
    const width = area.clientWidth, height = area.clientHeight;
    setView(prev => {
      const next = Math.max(min, Math.min(max, scale(prev.percent)));
      const ratio = next / prev.percent;
      return {
        percent: next,
        x: clamp(to.x + (prev.x - from.x) * ratio, (w * next / 100 - width) / 2),
        y: clamp(to.y + (prev.y - from.y) * ratio, (h * next / 100 - height) / 2),
      };
    });
  }

  function zoom(step: number) {
    change(p => p + step);
  }

  function point(e: { clientX: number; clientY: number }) {
    const box = stage.current!.getBoundingClientRect();
    return { x: e.clientX - box.left - box.width / 2, y: e.clientY - box.top - box.height / 2 };
  }

  function move(e: PointerEvent<HTMLImageElement>) {
    const points = pointers.current;
    if (!points.has(e.pointerId)) return;
    const before = gesture(points);
    points.set(e.pointerId, point(e));
    const after = gesture(points);
    const ratio = before.distance ? after.distance / before.distance : 1;
    change(p => p * ratio, before, after);
  }

  useLayoutEffect(() => {
    const el = dialog.current!, area = stage.current!;
    el.showModal();
    const resize = new ResizeObserver(() => change(p => p));
    resize.observe(area);
    function wheel(e: WheelEvent) {
      if (!e.deltaY) return;
      e.preventDefault();
      const amount = e.deltaMode === 0 ? Math.min(25, Math.abs(e.deltaY) / 4) : 25;
      change(p => p - Math.sign(e.deltaY) * amount, point(e));
    }
    area.addEventListener("wheel", wheel, { passive: false });
    return () => {
      resize.disconnect();
      area.removeEventListener("wheel", wheel);
      el.close();
    };
  }, []);

  return (
    <dialog className="lightbox" aria-label="论文插图" ref={dialog}
      onCancel={e => { e.preventDefault(); close(); }}
      onKeyDown={e => {
        if (e.ctrlKey || e.metaKey || e.altKey) return;
        if (e.key === "+" || e.key === "=") zoom(25);
        else if (e.key === "-") zoom(-25);
        else if (e.key === "0") setView(fit);
        else return;
        e.preventDefault();
      }}>
      <div ref={stage} className="figureStage" onClick={e => { if (e.target === e.currentTarget) close(); }}>
        {failed ? <p role="alert">插图加载失败，请关闭后重试。</p> : (
          <img ref={image} src={src} alt="论文插图" draggable={false}
            title="滚轮缩放 · 拖动查看 · 双击放大或还原"
            onError={() => setFailed(true)}
            onPointerDown={e => {
              if (e.button !== 0 || pointers.current.size >= 2) return;
              e.currentTarget.setPointerCapture(e.pointerId);
              pointers.current.set(e.pointerId, point(e));
            }}
            onPointerMove={move}
            onLostPointerCapture={e => pointers.current.delete(e.pointerId)}
            onDoubleClick={e => percent > 100 ? setView(fit) : change(() => 200, point(e))}
            style={{
              cursor: percent > 100 ? "grab" : "zoom-in",
              transform: `translate(-50%, -50%) translate(${x}px, ${y}px) scale(${percent / 100})`,
            }} />
        )}
      </div>
      <div className="row figureTools">
        <button title="缩小图片" disabled={failed || percent <= min} onClick={() => zoom(-25)}><Minus /></button>
        <output aria-label="图片缩放比例">{Math.round(percent)}%</output>
        <button title="放大图片" disabled={failed || percent >= max} onClick={() => zoom(25)}><Plus /></button>
        <button title="适应窗口 (0)" disabled={failed} onClick={() => setView(fit)}><Scan />适应窗口</button>
        <span className="sep" />
        <button title="关闭" onClick={close}><X /></button>
      </div>
    </dialog>
  );
}
