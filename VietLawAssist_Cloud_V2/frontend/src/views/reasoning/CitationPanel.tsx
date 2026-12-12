import { BookOpen, ChevronRight, Landmark } from "lucide-react";
import type { Citation, Provenance, StatuteRequest } from "@/api/types";

export type OpenSource = (req: StatuteRequest) => void;
export function CitationPanel({
  p,
  open,
  clauses = [],
}: {
  p?: Provenance;
  open: OpenSource;
  clauses?: Citation[];
}) {
  const hits = [
    ...(p?.statutory_hits ?? []),
    ...(p?.expanded_evidence ?? []),
    ...(p?.textbook_hits ?? []),
  ];
  const verified = p?.verified_parts?.source_ids ?? [];
  const forSource = (id?: string) => [
    ...new Set(
      clauses
        .filter((c) => c.article_id === id && c.clause_number != null)
        .map((c) => c.clause_number!),
    ),
  ];
  if (!hits.length && !verified.length)
    return <p className="sub">Chưa có văn bản đi kèm lời đáp.</p>;
  return (
    <section className="sources">
      <h3>Nguồn và căn cứ</h3>
      {hits.map((h, i) => {
        const id = h.article_id || h.doc_id;
        const article = h.doc_type === "article" && id;
        const checked = article && verified.includes(id!);
        const content = (
          <>
            <span className="source-icon">{article ? <Landmark /> : <BookOpen />}</span>
            <span className="source-main">
              <strong>
                {[
                  h.law_name || h.law_code,
                  h.article_number && "Điều " + h.article_number,
                  checked && forSource(id).length ? "Khoản " + forSource(id).join(", ") : "",
                  h.title || h.chapter || id,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </strong>
              <span className={checked ? "good" : "sub"}>
                {checked ? "Trích dẫn đã đối soát" : "Tài liệu tham khảo"}
              </span>
              {h.deprecation_warning && <span className="caution">{h.deprecation_warning}</span>}
            </span>
          </>
        );
        return article ? (
          <button
            className="source-row"
            key={i}
            onClick={() => open({ articleId: id, clauses: checked ? forSource(id) : [] })}
          >
            {content}
            <ChevronRight />
          </button>
        ) : (
          <details key={i}>
            <summary>{content}</summary>
            <p className="prose-text">{h.content || "Chưa có trích đoạn."}</p>
          </details>
        );
      })}
      {verified
        .filter((id) => !hits.some((h) => (h.article_id || h.doc_id) === id))
        .map((id) => (
          <div key={id} className="source-row">
            <Landmark />
            <span className="source-main">
              Trích dẫn đã đối soát · {id}
              <span className="sub">Chưa có thông tin văn bản để mở.</span>
            </span>
          </div>
        ))}
    </section>
  );
}
