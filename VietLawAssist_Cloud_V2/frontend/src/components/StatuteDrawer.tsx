import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { ArrowLeft, ArrowRight, Check, Copy } from "lucide-react";
import { articleUrl, studySection } from "@/context/evidence";
import type { ClauseNumber, StatuteRequest } from "@/api/types";
import { apiClient } from "@/api/client";
import { useBook } from "@/context/LocalBook";
import {
  byline,
  locator,
  sameBook,
  pdfDigest,
  cleanSection,
  isBook,
} from "@/context/textbook";
import "@/views/book-reader.css";
import { parseClauseNumber, lookupRows } from "@/context/article-lookup";
import { useResource } from "@/views/useResource";
import { Dialog, DialogContent, DialogTitle, DialogDescription } from "./ui/dialog";
import LegalMarkdownRenderer from "./LegalMarkdownRenderer";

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
        <h3>Phần khớp trong lời giải</h3>
        <blockquote className="quote">
          <mark>{request.context}</mark>
        </blockquote>
        <p className="sub">Đoạn học liệu tương ứng trong giáo trình Pháp luật Đại cương.</p>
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
  if (!note) return null;
  const section = studySection(note);
  const bibliography = [note.author, note.edition, note.license].filter(Boolean).join(" · ");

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
        <DialogTitle>{section ? "Học liệu F-LEARNING" : "Tài liệu giáo trình"}</DialogTitle>
        <DialogDescription>
          {section
            ? `Mục ${section} · ${note.title || "Pháp luật đại cương"}`
            : [note.chapter, note.title || "Pháp luật đại cương"].filter(Boolean).join(" · ")}
        </DialogDescription>
        {request.quote && (
          <blockquote className="quote">
            <p>{request.quote}</p>
          </blockquote>
        )}
        <div className="drawer-markdown">
          <LegalMarkdownRenderer content={note.content || "Chưa có trích đoạn."} />
        </div>
        {bibliography && <p className="sub">{bibliography}</p>}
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
  const [overrideArticleId, setOverrideArticleId] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    setOverrideArticleId(null);
    setCopied(false);
  }, [request.articleId]);

  const effectiveArticleId = overrideArticleId ?? request.articleId;
  const saved = request.snapshot;
  const archived =
    !overrideArticleId &&
    saved &&
    saved.content?.trim() &&
    (saved.article_id || saved.doc_id) === request.articleId
      ? saved
      : undefined;
  const hasLetteredClause = !overrideArticleId && request.clauses?.some((n) => typeof n === "string");
  const usesSavedEdition = Boolean(archived && hasLetteredClause);
  const {
    data: current,
    status,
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
      if (!overrideArticleId && request.preview && request.articleNumber && request.lawCode) {
        const ref = { articleNumber: request.articleNumber, lawCode: request.lawCode, asOf: request.asOf };
        const rows = lookupRows(await apiClient.lookupStatute(ref), ref);
        if (rows.length !== 1 || (request.asOf && rows[0]!.as_of !== request.asOf))
          throw Error("Hãy kiểm tra lại số điều và ngày áp dụng trong Tra cứu luật.");
        return rows[0]!;
      }
      if (!effectiveArticleId) throw Error("Không có mã nguồn cho điều luật này.");
      const item = await apiClient.getArticleById(effectiveArticleId, request.asOf);
      if (
        item.article_id !== effectiveArticleId ||
        (!overrideArticleId && request.lawCode && item.law_code !== request.lawCode) ||
        (!overrideArticleId && request.articleNumber && item.article_number !== request.articleNumber)
      )
        throw Error("Mã văn bản trả về không khớp.");
      return item;
    },
    JSON.stringify([effectiveArticleId, request.articleNumber, request.lawCode,
      request.clauses, request.point, request.asOf, usesSavedEdition, overrideArticleId]),
  );
  const a = archived ?? current;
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
  }, [a, keyword, request]);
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
        {!archived && current && (current.as_of || current.legal_update_notice || request.preview) && (
          <p className="sub">
            {current.as_of && "Ngày áp dụng " + current.as_of.slice(0, 10).split("-").reverse().join("/")}
            {current.legal_update_notice && <span className="block">{current.legal_update_notice}</span>}
            {request.preview ? " · Tra cứu theo đề" : ""}
          </p>
        )}
        {archived ? (
          !current && usesSavedEdition ? (
            <p className="sub" role="status">
              Hiển thị đúng bản lưu theo ngày đối chiếu.
            </p>
          ) : null
        ) : (
          status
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
              {(active === 1 || active === true || a.effective_date) && (
                <p className="sub">
                  {active === 1 || active === true ? "Còn hiệu lực" : ""}
                  {active === 1 || active === true
                    ? a.effective_date
                      ? " · Ngày hiệu lực " + a.effective_date
                      : ""
                    : a.effective_date
                      ? "Ngày hiệu lực " + a.effective_date
                      : ""}
                </p>
              )}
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
              <div className="flex flex-wrap items-center gap-2 pt-2">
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
                <button
                  type="button"
                  className="quiet flex items-center gap-1.5"
                  onClick={() => {
                    const header = [a.article_number && `Điều ${a.article_number}`, a.law_name || a.law_code, a.title]
                      .filter(Boolean)
                      .join(" — ");
                    void navigator.clipboard?.writeText(`${header}\n\n${raw}`).then(() => {
                      setCopied(true);
                      setTimeout(() => setCopied(false), 1800);
                    });
                  }}
                >
                  {copied ? <Check size={14} /> : <Copy size={14} />}
                  {copied ? "Đã sao chép" : "Sao chép điều luật"}
                </button>
                {(current?.prev_article_id || current?.next_article_id) && (
                  <div className="ml-auto flex items-center gap-1.5">
                    <button
                      type="button"
                      className="quiet small flex items-center gap-1"
                      disabled={!current?.prev_article_id}
                      onClick={() => {
                        if (current?.prev_article_id) setOverrideArticleId(current.prev_article_id);
                      }}
                    >
                      <ArrowLeft size={13} />
                      {current?.prev_article_number ? `Điều ${current.prev_article_number}` : "Điều trước"}
                    </button>
                    <button
                      type="button"
                      className="quiet small flex items-center gap-1"
                      disabled={!current?.next_article_id}
                      onClick={() => {
                        if (current?.next_article_id) setOverrideArticleId(current.next_article_id);
                      }}
                    >
                      {current?.next_article_number ? `Điều ${current.next_article_number}` : "Điều sau"}
                      <ArrowRight size={13} />
                    </button>
                  </div>
                )}
              </div>
            </div>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
