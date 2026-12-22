import { useLayoutEffect, useRef } from "react";
import { ArrowDown, ChevronRight } from "lucide-react";
import type { ExamPart, ExamProvenance, Hit } from "@/api/types";
import { examPartSource, lawHit, studySection } from "@/context/evidence";
import { jumpToExamPart } from "@/context/exam-jump";
import { examExcerpt, examSourceTargets } from "@/context/exam-response";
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
  ["academic_rule", "Giải thích theo học liệu"],
  ["evidence_only", "Chỉ có căn cứ tham khảo"],
]);

function formattedDay(day: string) {
  return day.split("-").reverse().join("/");
}

function Sources({ part, hits, open }: { part: ExamPart; hits: Hit[]; open: OpenSource }) {
  const targets = examSourceTargets(part);
  if (!targets.length) return null;
  return (
    <ul className="exam-sources" aria-label="Căn cứ của câu">
      {targets.map((target) => {
        const { id, asOf, explicitDate } = target;
        const key = id + "@" + (asOf ?? "");
        const date = explicitDate && asOf ? " · " + formattedDay(asOf) : "";
        const hit = examPartSource(hits, target);
        if (!hit || (!lawHit(hit) && !studySection(hit) && !hit.book))
          return <li className="sub" key={key}>{hit?.title || id}{date} · Không có trích đoạn để mở</li>;
        const title = lawHit(hit) && hit.article_number
          ? ["Điều " + hit.article_number, hit.law_code || hit.law_name].filter(Boolean).join(" · ")
          : hit.title || id;
        return (
          <li key={key}>
            <button
              type="button"
              className="quiet"
              onClick={() => {
                if (hit.book) open({ book: hit.book, fixture: hit.fixture, context: part.label });
                else if (studySection(hit)) open({ studyNote: hit, context: part.label });
                else open({ articleId: id, snapshot: hit, asOf, context: part.label });
              }}
            >
              {title}{date}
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
  const pendingJump = useRef<(() => void)>();
  useLayoutEffect(() => () => {
    pendingJump.current?.();
    pendingJump.current = undefined;
  }, [rootId]);

  function jump(trigger: HTMLButtonElement, label: string) {
    pendingJump.current?.();
    const body = document.getElementById(rootId)?.querySelector<HTMLElement>(".answer-body");
    pendingJump.current = body ? jumpToExamPart(body, trigger, label) : undefined;
  }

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
            const required = part.requires_results ?? [];
            const related = part.depends_on.filter((label) => !required.includes(label));
            const hasDatedSources = Object.values(part.source_dates ?? {}).some((ids) => ids.length > 0);
            return (
              <li key={part.label}>
                <div className="exam-part-heading">
                  <button type="button" className="quiet exam-jump" onClick={(event) => jump(event.currentTarget, part.label)}>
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
                      part.as_of && !hasDatedSources && "Đối chiếu ngày " + formattedDay(part.as_of),
                      origin,
                    ].filter(Boolean).join(" · ")}
                  </p>
                  {required.length > 0 && <p className="sub">Cần kết quả của {required.join(", ")}.</p>}
                  {related.length > 0 && <p className="sub">Có liên hệ với {related.join(", ")}.</p>}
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
