import { useEffect, type RefObject } from "react";

// Capture on the scroll pane, not a PDF.js page that can be recycled mid-drag.
export function usePdfPan(view: RefObject<HTMLDivElement | null>) {
  useEffect(() => {
    const pane = view.current!;
    const events = new AbortController();
    const options = { signal: events.signal };
    let drag: { id: number; x: number; y: number } | undefined;

    function stop() {
      if (!drag) return;
      const { id } = drag;
      drag = undefined;
      pane.classList.remove("pdfPanning");
      if (pane.hasPointerCapture(id)) pane.releasePointerCapture(id);
    }
    function end(e: PointerEvent) {
      if (drag?.id === e.pointerId) stop();
    }
    pane.addEventListener("pointerdown", e => {
      if (e.button !== 1 || e.pointerType !== "mouse") return;
      e.preventDefault();
      pane.setPointerCapture(e.pointerId);
      // Keep the grabbed point fixed, even when scroll offsets round to whole pixels.
      drag = { id: e.pointerId, x: pane.scrollLeft + e.clientX, y: pane.scrollTop + e.clientY };
      pane.classList.add("pdfPanning");
    }, options);
    pane.addEventListener("pointermove", e => {
      if (!drag || e.pointerId !== drag.id) return;
      if (!(e.buttons & 4)) return stop();
      const left = drag.x - e.clientX, top = drag.y - e.clientY;
      pane.scrollTo(left, top);
      // At an edge, reverse immediately rather than dragging back through overshoot.
      if (Math.abs(pane.scrollLeft - left) > 1) drag.x = pane.scrollLeft + e.clientX;
      if (Math.abs(pane.scrollTop - top) > 1) drag.y = pane.scrollTop + e.clientY;
    }, options);
    pane.addEventListener("pointerup", end, options);
    pane.addEventListener("pointercancel", end, options);
    pane.addEventListener("lostpointercapture", end, options);
    pane.addEventListener("auxclick", e => {
      if (e.button === 1) e.preventDefault();
    }, options);
    window.addEventListener("blur", stop, options);
    return () => {
      events.abort();
      stop();
    };
  }, [view]);
}
