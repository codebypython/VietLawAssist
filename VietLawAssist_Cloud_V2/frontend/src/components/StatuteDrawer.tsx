import { useEffect, useRef, useState } from "react";
import { officialUrl } from "@/context/evidence";
import type { StatuteRequest } from "@/api/types";
import { apiClient } from "@/api/client";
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
  const { data: a, status } = useResource(async () => {
    if (!request.articleId) throw Error("Không có mã nguồn cho điều luật này.");
    const item = await apiClient.getArticleById(request.articleId);
    if (item.article_id !== request.articleId) throw Error("Mã văn bản trả về không khớp.");
    return item;
  }, request.articleId);
  const verified = a?.verification_status === "verified_official";
  const active = a?.is_active;
  const raw = a?.content || a?.full_text || "";
  const href =
    officialUrl(a?.verification_source) ||
    officialUrl(a?.source_url as string) ||
    officialUrl(a?.source_doc);
  const section = useRef<HTMLParagraphElement>(null);
  const segments = raw.split(/\n(?=\s*(?:\d+[.)]|[a-zđ]\))\s)/i);
  let clause: number | undefined;
  useEffect(() => {
    if (a && !keyword.trim())
      section.current?.querySelector("mark")?.scrollIntoView({ block: "nearest" });
  }, [a, keyword]);
  const pieces = keyword.trim()
    ? raw.split(new RegExp("(" + keyword.trim().replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + ")", "gi"))
    : [raw];
  return (
    <Dialog open onOpenChange={(v) => !v && close()}>
      <DialogContent className="statute">
        <DialogTitle>
          {a ? "Điều " + a.article_number + " · " + a.law_name : "Nội dung điều luật"}
        </DialogTitle>
        <DialogDescription className="mt-1">{a?.title || "Văn bản từ kho luật"}</DialogDescription>
        {status}
        {a && (
          <>
            <div className="stack">
              {request.context && <p className="sub">Vị trí trong bài · {request.context}</p>}
              {a.law_code && <p>{a.law_code}</p>}
              {!!request.clauses?.length && (
                <strong>Khoản được trích dẫn · {request.clauses.join(", ")}</strong>
              )}
              <p className={verified ? "good" : "caution"}>
                {verified
                  ? "Đã đối chiếu văn bản chính thức"
                  : "Chưa xác minh với văn bản chính thức"}
              </p>
              <p className={active === 0 || active === false ? "caution" : "sub"}>
                {active === 0 || active === false
                  ? "Hết hiệu lực"
                  : active === 1 || active === true
                    ? "Còn hiệu lực theo kho luật"
                    : "Chưa có trạng thái hiệu lực"}
                {a.effective_date ? " · Ngày hiệu lực " + a.effective_date : ""}
              </p>
              {a.deprecation_warning && <p className="caution">{String(a.deprecation_warning)}</p>}
              {a.source_doc && <p className="sub">{a.source_doc}</p>}
              {href ? (
                <a className="inline-source" target="_blank" rel="noopener noreferrer" href={href}>
                  Mở văn bản chính thức ↗
                </a>
              ) : (
                a.verification_source && <p className="sub">{a.verification_source}</p>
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
                      const no = /^\s*(\d+)[.)]\s/.exec(part);
                      if (no) clause = Number(no[1]);
                      const point = /^\s*([a-zđ])\)\s/i.exec(part)?.[1];
                      const match =
                        !!clause &&
                        request.clauses?.includes(clause) &&
                        (!request.point || point === request.point);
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
