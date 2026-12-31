import { useEffect, useRef, useState } from "react";
import worker from "pdfjs-dist/build/pdf.worker.min.mjs?url";

// Render only the requested first page, from the browser's local File.
export default function IntakeCover({ file }: { file: File }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [status, setStatus] = useState("正在读取首页…");
  useEffect(() => {
    let cancelled = false;
    let task: ReturnType<typeof import("pdfjs-dist").getDocument> | undefined;
    async function draw() {
      const [lib, data] = await Promise.all([import("pdfjs-dist"), file.arrayBuffer()]);
      if (cancelled) return;
      lib.GlobalWorkerOptions.workerSrc = worker;
      task = lib.getDocument({
        data, cMapUrl: "/pdfjs/cmaps/", cMapPacked: true,
        standardFontDataUrl: "/pdfjs/standard_fonts/", useWasm: false,
      });
      const doc = await task.promise;
      const page = await doc.getPage(1);
      if (cancelled || !canvas.current) return;
      const base = page.getViewport({ scale: 1 });
      const viewport = page.getViewport({ scale: Math.min(1280 / base.width, 1800 / base.height) });
      const el = canvas.current;
      el.width = Math.ceil(viewport.width);
      el.height = Math.ceil(viewport.height);
      await page.render({ canvas: el, viewport }).promise;
      if (!cancelled) setStatus("");
    }
    draw().catch(() => {
      if (!cancelled) setStatus("首页预览失败，请在本机核对原件后再选择。");
    });
    return () => {
      cancelled = true;
      void task?.destroy();
    };
  }, [file]);
  return (
    <div className="intakeCover scroll">
      {status && <p role="status">{status}</p>}
      <canvas ref={canvas} hidden={!!status} aria-label={file.name + " 首页"} />
    </div>
  );
}
