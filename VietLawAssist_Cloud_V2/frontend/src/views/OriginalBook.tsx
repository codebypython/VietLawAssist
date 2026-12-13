import { useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, ZoomIn, ZoomOut } from "lucide-react";
import type { PDFDocumentProxy, RenderTask } from "pdfjs-dist";
import { useBook } from "@/context/LocalBook";
import { pdfDigest, sha256, type Span } from "@/context/textbook";
import { overlay } from "@/context/study";
import "./book-reader.css";

const expectedBytes = 32555958;

export default function OriginalBook({
  page,
  change,
  spans = [],
  dimensions,
}: {
  page: number;
  change: (p: number) => void;
  spans?: Span[];
  dimensions?: Record<string, [number, number]>;
}) {
  const { file, setFile } = useBook();
  const [error, warn] = useState("");
  const [busy, checking] = useState(false);
  const [doc, ready] = useState<PDFDocumentProxy>();
  const [zoom, resize] = useState(1);
  const [typed, type] = useState(String(page));
  const [width, measure] = useState(0);
  const [painted, paint] = useState(0);
  const surface = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLDivElement>(null);
  const revision = useRef(0);
  // Give PDF.js the same verified bytes once. Its worker can take ownership
  // of the buffer, so reopening the viewer reads from the local File again.
  const initial = useRef<{ file: File; bytes: ArrayBuffer }>();
  useEffect(
    () => () => {
      revision.current++;
    },
    [],
  );
  useEffect(() => type(String(page)), [page]);
  useEffect(() => {
    const el = surface.current;
    if (!el) return;
    const obs = new ResizeObserver(([r]) => measure(Math.floor(r.contentRect.width)));
    obs.observe(el);
    return () => obs.disconnect();
  }, [file]);
  useEffect(() => {
    if (!file) return;
    let active = true,
      dispose = () => {};
    ready(undefined);
    paint(0);
    (async () => {
      const checked = initial.current;
      initial.current = undefined;
      const [lib, worker, buffer] = await Promise.all([
        import("pdfjs-dist"),
        import("pdfjs-dist/build/pdf.worker.min.mjs?worker&url"),
        checked?.file === file ? checked.bytes : file.arrayBuffer(),
      ]);
      if (!active) return;
      lib.GlobalWorkerOptions.workerSrc = worker.default;
      const task = lib.getDocument({
        data: new Uint8Array(buffer),
        useWasm: false,
        enableXfa: false,
        disableAutoFetch: true,
        disableStream: true,
        disableFontFace: true,
      });
      dispose = () => {
        void task.destroy().catch(() => {});
      };
      const pdf = await task.promise;
      if (!active) return;
      if (pdf.numPages !== 298) throw Error();
      ready(pdf);
    })().catch(() => {
      if (active) warn("Không mở được bản PDF này. Vui lòng chọn lại tài liệu.");
    });
    return () => {
      active = false;
      dispose();
    };
  }, [file]);
  useEffect(() => {
    const holder = canvas.current;
    if (!holder || !width || !doc || !file) return;
    let active = true,
      render: RenderTask | undefined;
    paint(0);
    const el = document.createElement("canvas");
    (async () => {
      const sheet = await doc.getPage(page);
      if (!active) return;
      const base = sheet.getViewport({ scale: 1 });
      const logical = Math.floor(width * zoom);
      const ratio = Math.min(devicePixelRatio || 1, 2, 2200 / logical);
      const viewport = sheet.getViewport({ scale: (logical * ratio) / base.width });
      el.width = Math.ceil(viewport.width);
      el.height = Math.ceil(viewport.height);
      el.style.width = "100%";
      el.style.display = "block";
      el.setAttribute("aria-label", "Trang PDF " + page);
      render = sheet.render({ canvas: el, viewport, annotationMode: 0 });
      await render.promise;
      if (!active) return;
      holder.replaceChildren(el);
      paint(page);
      sheet.cleanup();
    })().catch(() => {
      if (active) warn("Không hiển thị được trang. Hãy thử mở lại PDF.");
    });
    return () => {
      active = false;
      render?.cancel();
      el.remove();
      el.width = 0;
      el.height = 0;
    };
  }, [doc, page, width, zoom, file]);
  const boxes = spans
    .filter((s) => s.pdf === page)
    .map((s) => overlay(s, dimensions?.[page]))
    .filter((b): b is number[] => !!b);
  const top = boxes[0]?.[1];
  useEffect(() => {
    const el = surface.current;
    if (!el || painted !== page) return;
    el.scrollTop =
      top == null ? 0 : Math.max(0, (el.scrollHeight * top) / 100 - el.clientHeight * 0.18);
    el.scrollLeft = 0;
  }, [painted, top, page]);
  function turn(n: number) {
    if (!Number.isInteger(n) || n < 1 || n > 298) type(String(page));
    else change(n);
  }
  async function choose(f?: File) {
    if (!f) return;
    const version = ++revision.current;
    warn("");
    checking(true);
    try {
      const bytes = f.size === expectedBytes ? await f.arrayBuffer() : undefined;
      if (!bytes || (await sha256(bytes)) !== pdfDigest) {
        if (revision.current === version)
          warn("Tệp khác bản 298 trang đã đối chiếu. Không thể gắn đúng vị trí trích dẫn.");
        return;
      }
      if (revision.current === version) {
        initial.current = { file: f, bytes };
        setFile(f);
      }
    } catch {
      if (revision.current === version) warn("Chưa đọc được tệp trên thiết bị này.");
    } finally {
      if (revision.current === version) checking(false);
    }
  }
  return (
    <section className="pdf-local" aria-label="Đọc giáo trình nguyên bản">
      {!file ? (
        <div className="local-pick">
          <h3>Mở bản PDF của bạn</h3>
          <p className="sub">
            Chọn bản 298 trang bạn có quyền sử dụng. Tệp chỉ mở trên thiết bị, không tải lên máy
            chủ. Khi tải lại trang, bạn cần chọn lại tệp.
          </p>
          <label>
            Chọn PDF để đọc trang {page}
            <input
              type="file"
              accept=".pdf,application/pdf"
              disabled={busy}
              onChange={(e) => {
                void choose(e.currentTarget.files?.[0]);
                e.currentTarget.value = "";
              }}
            />
          </label>
          {busy && <p role="status">Đang đối chiếu bản sách…</p>}
        </div>
      ) : (
        <>
          <div className="pdf-bar">
            <button aria-label="Trang trước" onClick={() => turn(page - 1)} disabled={page <= 1}>
              <ChevronLeft size={17} />
            </button>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                turn(Number(typed));
              }}
            >
              <input
                aria-label="Số trang PDF"
                inputMode="numeric"
                maxLength={3}
                value={typed}
                onChange={(e) => type(e.target.value)}
                onBlur={() => turn(Number(typed))}
              />{" "}
              / 298
            </form>
            <button aria-label="Trang sau" onClick={() => turn(page + 1)} disabled={page >= 298}>
              <ChevronRight size={17} />
            </button>
            <button
              aria-label="Thu nhỏ"
              disabled={zoom <= 0.75}
              onClick={() => resize(zoom - 0.25)}
            >
              <ZoomOut size={16} />
            </button>
            <button
              aria-label={Math.round(zoom * 100) + "% · Vừa chiều rộng"}
              onClick={() => resize(1)}
            >
              {Math.round(zoom * 100)}%
            </button>
            <button aria-label="Phóng to" disabled={zoom >= 3} onClick={() => resize(zoom + 0.25)}>
              <ZoomIn size={16} />
            </button>
            <button
              onClick={() => {
                warn("");
                ready(undefined);
                setFile(undefined);
              }}
            >
              Đóng tệp
            </button>
          </div>
          <div
            ref={surface}
            className="pdf-surface"
            role="region"
            aria-label={"Trang PDF " + page}
            tabIndex={0}
          >
            {painted !== page && !error && <p role="status">Đang mở trang {page}…</p>}
            <div className="pdf-paper" style={{ width: zoom * 100 + "%" }}>
              <div ref={canvas} />
              {painted === page &&
                boxes.map(([x, y, w, h], i) => (
                  <span
                    key={i}
                    className="pdf-focus"
                    role="img"
                    style={{ left: x + "%", top: y + "%", width: w + "%", height: h + "%" }}
                    aria-label="Vị trí đoạn liên quan"
                  />
                ))}
            </div>
          </div>
        </>
      )}
      {error && (
        <p className="callout" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
