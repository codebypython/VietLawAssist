import { useEffect, useRef, useState } from "react";
import { needsDateReview, articleUrl, sourceChanged } from "@/context/evidence";
import type { StatuteRequest } from "@/api/types";
import { apiClient } from "@/api/client";
import { lookupRows } from "@/context/article-lookup";
import { useResource } from "@/views/useResource";
import { Dialog, DialogContent, DialogTitle, DialogDescription } from "./ui/dialog";

export default function StatuteDrawer({
  request,
  close,
  ask,
}: {
  request: StatuteRequest;
  close: () => void;
  ask: (s: string) => void;
}) {
  const [keyword, set] = useState("");
  const {
    data: current,
    status,
    error,
    refresh,
  } = useResource(
    async () => {
      if (request.preview && request.articleNumber && request.lawCode) {
        const ref = { articleNumber: request.articleNumber, lawCode: request.lawCode };
        const rows = lookupRows(await apiClient.lookupStatute(ref), ref);
        if (rows.length !== 1)
          throw Error("Chưa xác định được văn bản. Hãy kiểm tra số điều trong Tra cứu luật.");
        return rows[0]!;
      }
      if (!request.articleId) throw Error("Không có mã nguồn cho điều luật này.");
      const item = await apiClient.getArticleById(request.articleId);
      if (
        item.article_id !== request.articleId ||
        (request.lawCode && item.law_code !== request.lawCode) ||
        (request.articleNumber && item.article_number !== request.articleNumber)
      )
        throw Error("Mã văn bản trả về không khớp.");
      return item;
    },
    JSON.stringify([request.articleId, request.articleNumber, request.lawCode]),
  );
  const saved = request.snapshot;
  const archived =
    saved && saved.content?.trim() && (saved.article_id || saved.doc_id) === request.articleId
      ? saved
      : undefined;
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
  const segments = raw.split(/\n(?=\s*(?:\d+[.)]|[a-zđ]\))\s)/i);
  let clause: number | undefined;
  const targets = segments.map((part) => {
    const no = /^\s*(\d+)[.)]\s/.exec(part);
    if (no) clause = Number(no[1]);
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
            {request.asOf ? " · Ngày đối chiếu " + request.asOf.slice(0, 10) : ""}
          </p>
        )}
        {!archived && current && (
          <p className="sub">
            Văn bản đang có trong kho
            {request.preview ? " · Tra cứu theo đề, chưa phải căn cứ của lời giải." : ""}
          </p>
        )}
        {archived ? (
          error ? (
            <div role="status" className="callout">
              Không đối chiếu được với kho hiện tại. Bạn vẫn có thể đọc bản lưu.{" "}
              <button type="button" className="quiet" onClick={refresh}>
                Thử lại
              </button>
            </div>
          ) : !current ? (
            <p className="sub" role="status">
              Đang đối chiếu bản lưu với kho hiện tại…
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
              <summary>So sánh với bản đang có trong kho</summary>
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
