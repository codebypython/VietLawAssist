import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { needsDateReview, articleUrl, sourceChanged, studySection } from "@/context/evidence";
import type { ClauseNumber, StatuteRequest } from "@/api/types";
import { apiClient } from "@/api/client";
import { useBook } from "@/context/LocalBook";
import {
  byline,
  locator,
  reviewLabel,
  sameBook,
  pdfDigest,
  cleanSection,
  isBook,
} from "@/context/textbook";
import "@/views/book-reader.css";
import { parseClauseNumber, lookupRows } from "@/context/article-lookup";
import { useResource } from "@/views/useResource";
import { Dialog, DialogContent, DialogTitle, DialogDescription } from "./ui/dialog";

const OriginalBook = lazy(() => import("@/views/OriginalBook"));
export default function StatuteDrawer(props: {
  openLesson?: () => void;
  request: StatuteRequest;
  close: () => void;
  ask: (s: string) => void;
}) {
  const { request, close } = props;
  const u = request.book;
  const { catalog, remember } = useBook();
  const [missingMap, setMissingMap] = useState(false);
  const linked = !!u && !request.fixture && u.source_sha256 === pdfDigest;
  const available = !!u && !!catalog && sameBook(u, catalog) && !!catalog.dimensions;
  const [original, read] = useState(false);
  const [pdf, change] = useState(u?.spans[0].pdf ?? 1);
  useEffect(() => {
    if (!linked || available || !u) return;
    setMissingMap(false);
    let keep = true;
    apiClient
      .getCurriculumChapters()
      .then((data) => {
        if (!keep) return;
        if (
          data.textbook298 &&
          isBook(data.textbook298) &&
          sameBook(u, data.textbook298) &&
          data.textbook298.dimensions
        )
          remember(data.textbook298);
        else setMissingMap(true);
      })
      .catch(() => {
        if (keep) setMissingMap(true);
      });
    return () => {
      keep = false;
    };
  }, [linked, available, u, remember]);
  useEffect(() => {
    if (!u || !request.returnHref || !matchMedia("(min-width:960px)").matches) return;
    const id = requestAnimationFrame(() => {
      const claim = document.querySelector<HTMLElement>(
        '.answer-body a[href="' + request.returnHref + '"]',
      );
      claim?.scrollIntoView({ block: "center", inline: "nearest" });
    });
    return () => cancelAnimationFrame(id);
  }, [u, request.returnHref, original]);
  if (request.studyNote) return <StudyNoteDrawer request={request} close={close} />;
  if (!u) return <LawDrawer {...props} />;
  return (
    <Dialog open onOpenChange={(value) => !value && close()}>
      <DialogContent className={"statute book-side" + (original ? " with-pdf" : "")}>
        <DialogTitle>
          {request.fixture ? "Học liệu mô phỏng" : "Giáo trình Pháp luật đại cương 2023"}
        </DialogTitle>
        <DialogDescription>
          Chương {u.chapter_number} · {u.chapter_title}
        </DialogDescription>
        <h3>{cleanSection(u)}</h3>
        <p>{locator(u)}</p>
        {!request.fixture && <p className="sub">{byline}</p>}
        {linked && available && u.section && props.openLesson && (
          <button className="quiet" onClick={props.openLesson}>
            Mở mục {u.section} trong học liệu
          </button>
        )}
        {linked && (
          <button className="soft" onClick={() => read(!original)}>
            {original ? "Ẩn PDF" : "Mở PDF cạnh lời giải"}
          </button>
        )}
        {original && missingMap && (
          <p role="status" className="sub">
            Chưa có bản đồ trang phù hợp. Bạn vẫn có thể mở PDF để đối chiếu.
          </p>
        )}
        {original && (
          <Suspense fallback={<p role="status">Đang mở trình đọc…</p>}>
            {u.spans.length > 1 && (
              <nav aria-label="Trang trích dẫn">
                {[...new Set(u.spans.map((s) => s.pdf))].map((page) => (
                  <button
                    className="quiet"
                    key={page}
                    aria-current={pdf === page}
                    onClick={() => {
                      change(page);
                    }}
                  >
                    PDF {page}
                  </button>
                ))}
              </nav>
            )}
            <OriginalBook
              page={pdf}
              change={change}
              spans={u.spans}
              dimensions={catalog && sameBook(u, catalog) ? catalog.dimensions : undefined}
            />
          </Suspense>
        )}
        <p className="sub">{reviewLabel(u)}</p>
        <aside className="callout">
          Trang chưa xác minh. Nguồn dùng cho lý thuyết. Khi áp dụng luật, hãy kiểm tra văn bản còn
          hiệu lực.
        </aside>
        <h3>Phần khớp trong lời giải</h3>
        <blockquote className="quote">
          <mark>{request.context}</mark>
        </blockquote>
        <p className="sub">
          Đã tìm thấy đoạn tương ứng trong ngữ cảnh cấp cho mô hình. Đối chiếu thêm ở bản sách cá
          nhân.
        </p>
        <details style={{ overflowWrap: "anywhere" }}>
          <summary>Thông tin nguồn</summary>
          <p className="sub">{u.doc_id}</p>
          <p className="sub">SHA-256 đoạn · {u.sha256}</p>
          <p className="sub">SHA-256 bản gốc · {u.source_sha256}</p>
          <p className="sub">SHA-256 dữ liệu · {u.corpus_sha256}</p>
        </details>
        <button
          className="soft"
          onClick={() => {
            close();
            requestAnimationFrame(() => {
              const target = document.querySelector<HTMLElement>(
                '.answer-body a[href="' + request.returnHref + '"]',
              );
              target?.focus({ preventScroll: true });
              target?.scrollIntoView({ block: "center" });
            });
          }}
        >
          Về nhận định
        </button>
      </DialogContent>
    </Dialog>
  );
}

function StudyNoteDrawer({ request, close }: { request: StatuteRequest; close: () => void }) {
  const note = request.studyNote;
  const section = note && studySection(note);
  if (!section || !note) return null;

  function returnToReference() {
    close();
    requestAnimationFrame(() => {
      const reference = [...document.querySelectorAll<HTMLAnchorElement>(".answer-body a")]
        .find((anchor) => anchor.getAttribute("href") === request.returnHref);
      reference?.focus({ preventScroll: true });
      reference?.scrollIntoView({ block: "center" });
    });
  }

  return (
    <Dialog open onOpenChange={(value) => !value && close()}>
      <DialogContent className="statute book-side">
        <DialogTitle>Học liệu F-LEARNING</DialogTitle>
        <DialogDescription>Mục {section} · {note.title || "Pháp luật đại cương"}</DialogDescription>
        <p className="prose-text" style={{ whiteSpace: "pre-line" }}>{note.content}</p>
        <p className="sub">Học liệu dùng để giải thích lý luận.</p>
        {request.returnHref && (
          <button className="soft" onClick={returnToReference}>Về trích dẫn</button>
        )}
      </DialogContent>
    </Dialog>
  );
}

function LawDrawer({
  request,
  close,
  ask,
}: {
  request: StatuteRequest;
  close: () => void;
  ask: (s: string) => void;
}) {
  const [keyword, set] = useState("");
  const saved = request.snapshot;
  const archived =
    saved && saved.content?.trim() && (saved.article_id || saved.doc_id) === request.articleId
      ? saved
      : undefined;
  const hasLetteredClause = request.clauses?.some((n) => typeof n === "string");
  const usesSavedEdition = Boolean(archived && hasLetteredClause);
  const {
    data: current,
    status,
    error,
    refresh,
  } = useResource(
    async () => {
      if (usesSavedEdition) return null;
      if (hasLetteredClause) {
        const clause = request.clauses?.[0];
        if (request.clauses?.length !== 1 || !request.articleNumber || !request.lawCode)
          throw Error("Chưa đủ thông tin để tra đúng khoản luật.");
        const ref = { articleNumber: request.articleNumber, lawCode: request.lawCode, clause,
          point: request.point, asOf: request.asOf };
        const rows = lookupRows(await apiClient.lookupStatute(ref), ref);
        if (rows.length !== 1 || (request.asOf && rows[0]!.as_of !== request.asOf))
          throw Error("Khoản luật trả về không khớp ngày áp dụng hoặc số khoản.");
        return rows[0]!;
      }
      if (request.preview && request.articleNumber && request.lawCode) {
        const ref = { articleNumber: request.articleNumber, lawCode: request.lawCode, asOf: request.asOf };
        const rows = lookupRows(await apiClient.lookupStatute(ref), ref);
        if (rows.length !== 1 || (request.asOf && rows[0]!.as_of !== request.asOf))
          throw Error("Hãy kiểm tra lại số điều và ngày áp dụng trong Tra cứu luật.");
        return rows[0]!;
      }
      if (!request.articleId) throw Error("Không có mã nguồn cho điều luật này.");
      const item = await apiClient.getArticleById(request.articleId, request.asOf);
      if (
        item.article_id !== request.articleId ||
        (request.lawCode && item.law_code !== request.lawCode) ||
        (request.articleNumber && item.article_number !== request.articleNumber)
      )
        throw Error("Mã văn bản trả về không khớp.");
      return item;
    },
    JSON.stringify([request.articleId, request.articleNumber, request.lawCode,
      request.clauses, request.point, request.asOf, usesSavedEdition]),
  );
  const a = archived ?? current;
  const activeWarning = request.conflictingVersions || (!!a && needsDateReview(a, request.asOf));
  const changed = !!(archived && current && sourceChanged(archived, current));
  const verified =
    !request.conflictingVersions &&
    a?.verification_status === "verified_official" &&
    !!a.verification_source?.trim();
  const active = a?.is_active;
  const raw = a?.content || current?.full_text || "";
  const normalize = (s: string) => s.replace(/\r\n?/g, "\n").trim();
  const quote = request.quote && normalize(request.quote);
  const mismatch = !!(a && quote && !normalize(raw).includes(quote));
  const href = a && articleUrl(a);
  const section = useRef<HTMLParagraphElement>(null);
  const segments = raw.split(/\n(?=\s*(?:\d+[a-zđ]?[.)]|[a-zđ]\))\s)/i);
  let clause: ClauseNumber | undefined;
  const targets = segments.map((part) => {
    const no = /^\s*(\d+[a-zđ]?)[.)]\s/i.exec(part);
    if (no) clause = parseClauseNumber(no[1]);
    const point = /^\s*([a-zđ])\)\s/i.exec(part)?.[1];
    return !!clause &&
      request.clauses?.includes(clause) &&
      (!request.point || point?.toLowerCase() === request.point.toLowerCase())
      ? clause
      : undefined;
  });
  const missing = !!raw && request.clauses?.some((n) => !targets.includes(n));
  useEffect(() => {
    if (a && !keyword.trim())
      section.current?.querySelector("mark")?.scrollIntoView({ block: "nearest" });
  }, [a, keyword, changed, request]);
  const pieces = keyword.trim()
    ? raw.split(new RegExp("(" + keyword.trim().replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + ")", "gi"))
    : [raw];
  return (
    <Dialog open onOpenChange={(v) => !v && close()}>
      <DialogContent className="statute">
        <DialogTitle>
          {a
            ? [a.article_number && "Điều " + a.article_number, a.law_name || a.law_code]
                .filter(Boolean)
                .join(" · ") || "Nội dung điều luật"
            : "Nội dung điều luật"}
        </DialogTitle>
        <DialogDescription className="mt-1">{a?.title || "Văn bản từ kho luật"}</DialogDescription>
        {archived && (
          <p className="sub">
            Bản lưu cùng lời giải
            {request.asOf ? " · Ngày áp dụng " + request.asOf.slice(0, 10).split("-").reverse().join("/") : ""}
          </p>
        )}
        {!archived && current && (
          <p className="sub">
            Văn bản đang có trong kho
            {current.as_of && " · Ngày áp dụng " + current.as_of.slice(0, 10).split("-").reverse().join("/")}
            {current.legal_update_notice && <span className="block">{current.legal_update_notice}</span>}
            {request.preview ? " · Tra cứu theo đề, chưa phải căn cứ của lời giải." : ""}
          </p>
        )}
        {archived ? (
          error ? (
            <div role="status" className="callout">
              Chưa đối chiếu được điều luật theo ngày áp dụng. Bạn vẫn có thể đọc bản lưu.{" "}
              <button type="button" className="quiet" onClick={refresh}>
                Thử lại
              </button>
            </div>
          ) : !current ? (
            <p className="sub" role="status">
              {usesSavedEdition ? "Hiển thị đúng bản lưu theo ngày đối chiếu." :
                "Đang đối chiếu bản lưu với kho hiện tại…"}
            </p>
          ) : null
        ) : (
          status
        )}
        {request.conflictingVersions && (
          <p role="alert" className="callout review-note">
            Bài lưu có nhiều phiên bản của điều luật này. Hãy kiểm tra văn bản chính thức trước khi
            sử dụng.
          </p>
        )}
        {changed && (
          <aside role="alert" className="callout review-note">
            <strong>Câu trả lời có thể chưa chính xác</strong>
            <p>Văn bản trong kho đã thay đổi. Phần bên dưới giữ nguyên bản lưu khi làm bài.</p>
            <details>
              <summary>So sánh với bản trong kho cho cùng ngày áp dụng</summary>
              <p className="sub">
                {[current?.law_name, current?.source_doc, current?.effective_date]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
              <p className="prose-text">{current?.content || current?.full_text}</p>
            </details>
          </aside>
        )}
        {quote && (
          <blockquote className="quote">
            <strong>Trích đoạn đã lưu</strong>
            <p className="prose-text">{quote}</p>
            {mismatch && (
              <p className="caution" role="alert">
                Trích đoạn không khớp với nội dung điều luật đang hiển thị. Hãy kiểm tra lại văn bản
                gốc.
              </p>
            )}
          </blockquote>
        )}
        {a && (
          <>
            <div className="stack">
              {request.context && <p className="sub">Vị trí trong bài · {request.context}</p>}
              {!a.law_name && a.law_code && <p>{a.law_code}</p>}
              {request.point && <strong>Điểm được trích dẫn · {request.point}</strong>}
              {!!request.clauses?.length && (
                <strong>Khoản được trích dẫn · {request.clauses.join(", ")}</strong>
              )}
              <p className={verified ? "good" : "caution"}>
                {archived && "Bản lưu · "}
                {verified
                  ? "Đã đối chiếu văn bản chính thức"
                  : "Chưa xác minh với văn bản chính thức"}
              </p>
              <p className={activeWarning ? "caution" : "sub"}>
                {archived && "Bản lưu · "}
                {activeWarning
                  ? "Cần kiểm tra hiệu lực tại ngày làm bài"
                  : active === 1 || active === true
                    ? "Còn hiệu lực theo kho luật"
                    : "Chưa có trạng thái hiệu lực"}
                {a.effective_date ? " · Ngày hiệu lực " + a.effective_date : ""}
              </p>
              {a.deprecation_warning && <p className="caution">{String(a.deprecation_warning)}</p>}
              {(a.document_number || a.source_doc) && (
                <p className="sub">{String(a.document_number || a.source_doc)}</p>
              )}
              {href ? (
                <a className="inline-source" target="_blank" rel="noopener noreferrer" href={href}>
                  Mở văn bản chính thức ↗
                </a>
              ) : (
                a.verification_source && <p className="sub">{a.verification_source}</p>
              )}
              {missing && (
                <p className="caution" role="status">
                  Chưa định vị được khoản hoặc điểm yêu cầu. Hãy đối chiếu toàn văn bên dưới.
                </p>
              )}
              <input
                aria-label="Tìm trong điều luật"
                placeholder="Đánh dấu từ trong điều luật"
                className="field"
                value={keyword}
                onChange={(e) => set(e.target.value)}
              />
              {keyword.trim() && (
                <span role="status" className="sub">
                  {(pieces.length - 1) / 2} vị trí
                </span>
              )}
              <p className="prose-text" ref={section}>
                {!keyword.trim()
                  ? segments.map((part, i) => {
                      const match = !!targets[i];
                      return (
                        <span key={i}>
                          {i ? "\n" : ""}
                          {match ? <mark>{part}</mark> : part}
                        </span>
                      );
                    })
                  : pieces.map((part, i) => (i % 2 ? <mark key={i}>{part}</mark> : part))}
              </p>
              <button
                className="primary"
                onClick={() =>
                  ask(
                    "Giải thích Điều " +
                      a.article_number +
                      " " +
                      a.law_name +
                      " và cho ví dụ áp dụng.",
                  )
                }
              >
                Hỏi về điều này
              </button>
            </div>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
