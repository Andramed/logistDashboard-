import { useEffect, useRef, useState } from "react";
import {
  getDocument,
  GlobalWorkerOptions,
  type PDFDocumentProxy,
} from "pdfjs-dist";
import { RotateCw, Minus, Plus, ChevronLeft, ChevronRight } from "lucide-react";
import { api } from "./api/toyota";
GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url,
).href;

export function Scan({
  id,
  page,
  go,
}: {
  id: string;
  page: number;
  go: (page: number) => void;
}) {
  const [pdf, setPdf] = useState<PDFDocumentProxy>();
  const [error, setError] = useState(false);
  const [zoom, scale] = useState(100),
    [rotation, rotate] = useState(0);
  const pane = useRef<HTMLDivElement>(null);
  const [width, resize] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    let task: ReturnType<typeof getDocument> | undefined;
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width) resize(entry.contentRect.width);
    });
    observer.observe(pane.current!);
    async function load() {
      const data = await (
        await api.source(id, controller.signal)
      ).arrayBuffer();
      controller.signal.throwIfAborted();
      task = getDocument({
        data,
        isEvalSupported: false,
        useSystemFonts: true,
      });
      setPdf(await task.promise);
    }
    load().catch(() => {
      if (!controller.signal.aborted) setError(true);
    });
    return () => {
      observer.disconnect();
      controller.abort();
      void task?.destroy();
    };
  }, [id]);
  useEffect(() => {
    if (!pdf || !width) return;
    const root = pane.current!;
    let stopped = false;
    let render:
      | ReturnType<Awaited<ReturnType<PDFDocumentProxy["getPage"]>>["render"]>
      | undefined;
    async function paint(doc: PDFDocumentProxy) {
      const sheet = await doc.getPage(page);
      if (stopped) return;
      const angle = (rotation + sheet.rotate) % 360;
      const base = sheet.getViewport({ scale: 1, rotation: angle });
      const viewport = sheet.getViewport({
        scale: Math.min(
          ((Math.max(1, width - 24) * zoom) / 100 / base.width) * 2,
          6000 / Math.max(base.width, base.height),
        ),
        rotation: angle,
      });
      const canvas = document.createElement("canvas");
      canvas.width = viewport.width;
      canvas.height = viewport.height;
      canvas.style.width = viewport.width / 2 + "px";
      root.replaceChildren(canvas);
      root.scrollTo(0, 0);
      render = sheet.render({ canvas, viewport });
      await render.promise;
    }
    root.replaceChildren();
    setError(false);
    paint(pdf).catch(() => {
      if (!stopped) setError(true);
    });
    return () => {
      stopped = true;
      render?.cancel();
    };
  }, [pdf, width, page, rotation, zoom]);
  return (
    <section className="scan">
      <div className="tools">
        <button
          aria-label="Pagina precedentă"
          disabled={page <= 1}
          onClick={() => go(page - 1)}
        >
          <ChevronLeft />
        </button>
        {page} / {pdf?.numPages ?? "…"}
        <button
          aria-label="Pagina următoare"
          disabled={!pdf || page >= pdf.numPages}
          onClick={() => go(page + 1)}
        >
          <ChevronRight />
        </button>
        <button
          aria-label="Micșorează"
          disabled={zoom <= 50}
          onClick={() => scale(zoom - 25)}
        >
          <Minus />
        </button>
        {zoom}%
        <button
          aria-label="Mărește"
          disabled={zoom >= 300}
          onClick={() => scale(zoom + 25)}
        >
          <Plus />
        </button>
        <button
          aria-label="Rotește"
          onClick={() => rotate((rotation + 90) % 360)}
        >
          <RotateCw />
        </button>
        <button
          onClick={() => {
            rotate(0);
            scale(175);
            pane.current?.scrollTo(0, 0);
          }}
        >
          Vezi antetul
        </button>
      </div>
      {error && (
        <p role="alert">
          Originalul nu poate fi afișat. Redeschide verificarea.
        </p>
      )}
      <div
        ref={pane}
        className="paperView"
        tabIndex={0}
        aria-label="Original PDF"
      />
    </section>
  );
}
