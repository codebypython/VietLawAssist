import { ArrowDown, ChevronRight } from "lucide-react";
import type { ExamPart, ExamProvenance, Hit } from "@/api/types";
import { lawHit, selectPartSource, studySection } from "@/context/evidence";
import { examExcerpt, examHeading } from "@/context/exam-response";
import { type OpenSource } from "./CitationPanel";
import { modes } from "./constants";
import "./exam-overview.css";

const statuses: Record<ExamPart["status"], string> = {
  answer: "Đã trả lời",
  clarification: "Cần thêm dữ kiện",
  abstain: "Chưa đủ căn cứ",
  error: "Lỗi xử lý",
  partial: "Trả lời một phần",
};

const origins = new Map([
  ["llm", "Mô hình soạn"],
  ["llm_repaired", "Mô hình soạn và hiệu chỉnh"],
  ["symbolic", "Bộ giải theo quy tắc"],
  ["evidence_rule", "Bộ giải theo quy tắc"],
  ["evidence_only", "Chỉ có căn cứ tham khảo"],
]);

function jumpToPart(rootId: string, label: string) {
  const body = document.getElementById(rootId)?.querySelector<HTMLElement>(".answer-body");
  if (!body) return;
  const section = body.closest("details");
  if (section) section.open = true;
  const heading = Array.from(body.querySelectorAll<HTMLHeadingElement>("h3")).find(
    (node) => examHeading(node.textContent ?? "") === examHeading(label),
  );
  const destination = heading ?? body;
  destination.tabIndex = -1;
  destination.focus({ preventScroll: true });
  destination.scrollIntoView({ block: "start" });
}

function Sources({ part, hits, open }: { part: ExamPart; hits: Hit[]; open: OpenSource }) {
  if (!part.source_ids.length) return null;
  return (
    <ul className="exam-sources" aria-label="Căn cứ của câu">
      {part.source_ids.map((id) => {
        const hit = selectPartSource(hits, id, part.as_of);
        if (!hit || (!lawHit(hit) && !studySection(hit) && !hit.book))
          return <li className="sub" key={id}>{hit?.title || id} · Không có trích đoạn để mở</li>;
        const title = lawHit(hit) && hit.article_number
          ? ["Điều " + hit.article_number, hit.law_code || hit.law_name].filter(Boolean).join(" · ")
          : hit.title || id;
        return (
          <li key={id}>
            <button
              type="button"
              className="quiet"
              onClick={() => {
                if (hit.book) open({ book: hit.book, fixture: hit.fixture, context: part.label });
                else if (studySection(hit)) open({ studyNote: hit, context: part.label });
                else open({ articleId: id, snapshot: hit, asOf: part.as_of, context: part.label });
              }}
            >
              {title}
              <ChevronRight aria-hidden="true" />
            </button>
          </li>
        );
      })}
    </ul>
  );
}

export function ExamOverview({ exam, query, rootId, hits, open }: {
  exam: ExamProvenance;
  query: string;
  rootId: string;
  hits: Hit[];
  open: OpenSource;
}) {
  const answered = exam.parts.filter((part) => part.status === "answer").length;
  const titleId = rootId + "-outline";
  return (
    <>
      <p className="exam-coverage">
        <strong>Đã trả lời {answered}/{exam.parts.length} câu, ý.</strong>
        {!exam.complete && " Bài giải còn nội dung cần bổ sung hoặc kiểm tra."}
      </p>
      <nav aria-labelledby={titleId} className="exam-outline" data-no-export>
        <h3 id={titleId}>Mục lục lời giải</h3>
        <ul className="exam-parts">
          {exam.parts.map((part) => {
            const excerpt = examExcerpt(query, part);
            const origin = origins.get(part.source);
            return (
              <li key={part.label}>
                <div className="exam-part-heading">
                  <button type="button" className="quiet exam-jump" onClick={() => jumpToPart(rootId, part.label)}>
                    {part.label}
                    <ArrowDown aria-hidden="true" />
                  </button>
                  <span className={part.status === "answer" ? "sub" : "caution"}>{statuses[part.status]}</span>
                </div>
                <details className="exam-part-detail">
                  <summary>Chi tiết <span className="sr-only">{part.label}</span></summary>
                  {excerpt && <p className="exam-question-excerpt">{excerpt}</p>}
                  <p className="sub">
                    {[
                      Object.prototype.hasOwnProperty.call(modes, part.mode) ? modes[part.mode] : undefined,
                      part.as_of && "Đối chiếu ngày " + part.as_of.split("-").reverse().join("/"),
                      origin,
                    ].filter(Boolean).join(" · ")}
                  </p>
                  {part.depends_on.length > 0 && <p className="sub">Dùng kết quả của {part.depends_on.join(", ")}.</p>}
                  <Sources part={part} hits={hits} open={open} />
                </details>
              </li>
            );
          })}
        </ul>
      </nav>
    </>
  );
}
