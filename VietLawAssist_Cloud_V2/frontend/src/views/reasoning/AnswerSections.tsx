import type { ReactNode } from "react";
import type { ChatInterpretation, EvidenceCoverage } from "@/api/types";
import { modes } from "./constants";

export function AnswerSection({ title, badge, expanded, noExport, children }: {
  title: string;
  badge?: number;
  expanded?: boolean;
  noExport?: boolean;
  children: ReactNode;
}) {
  return (
    <details className="answer-section" open={expanded} {...(noExport ? { "data-no-export": "" } : {})}>
      <summary>
        {title}
        {badge !== undefined && <span className="answer-section-count sub">({badge})</span>}
      </summary>
      <div className="answer-section-content">{children}</div>
    </details>
  );
}

const factStatus: Record<string, string> = {
  inferred: "Suy ra từ đề",
  assumed: "Giả định",
  unknown: "Chưa xác định",
  missing: "Chưa xác định",
  not_stated: "Chưa nêu trong đề",
  ambiguous: "Chưa rõ từ đề",
  invalid: "Cần kiểm tra lại",
};

export function Understanding({ data, mode, displayField }: {
  data?: ChatInterpretation;
  mode: string;
  displayField: (field: string) => string;
}) {
  const detected = data?.mode ?? mode;
  return (
    <>
      <dl className="interpreted-grid">
        <dt>Dạng bài</dt>
        <dd>{Object.prototype.hasOwnProperty.call(modes, detected) ? modes[detected] : "Pháp luật đại cương"}</dd>
        {data?.intent && <><dt>Yêu cầu</dt><dd>{data.intent}</dd></>}
      </dl>
      {data?.summary && <p className="interpreted-list">{data.summary}</p>}
      {(data?.sub_questions?.length ?? 0) > 1 ? (
        <div className="interpreted-list">
          <strong>Các câu hỏi thành phần</strong>
          <ol>
            {data?.sub_questions?.map((question, i) => <li key={i}>{question}</li>)}
          </ol>
        </div>
      ) : null}
      {data?.facts?.length ? (
        <div className="interpreted-list">
          <strong>Dữ kiện</strong>
          <ul>
            {data.facts.map(({ label, value, status, fromPrevious }, i) => {
              const state = status && Object.prototype.hasOwnProperty.call(factStatus, status)
                ? factStatus[status] : undefined;
              return (
                <li key={i}>
                  <strong>{displayField(label)}</strong>{" · "}
                  {value === true ? "Có" : value === false ? "Không"
                    : value?.toLocaleString("vi-VN") ?? state ?? "Chưa xác định"}
                  {value !== null && state && <span className="sub"> · {state}</span>}
                  {fromPrevious && <span className="sub"> · Từ lượt trước</span>}
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}
      {data?.assumptions?.length ? (
        <div className="interpreted-list">
          <strong>Giả định</strong>
          <ul>{data.assumptions.map((assumption, i) => <li key={i}>{assumption}</li>)}</ul>
        </div>
      ) : null}
    </>
  );
}

export function EvidenceSummary({ coverage, asOf }: { coverage?: EvidenceCoverage; asOf?: string }) {
  return (
    <>
      {asOf && <p>Ngày đối chiếu {asOf.slice(0, 10)}</p>}
      {coverage?.packed != null && (coverage.packed > 0 || (coverage.total ?? 0) > 0) && (
        <p>
          {coverage.total == null
            ? `${coverage.packed} đoạn được đưa vào phần căn cứ.`
            : `${coverage.packed}/${coverage.total} đoạn tìm được được đưa vào phần căn cứ.`}
        </p>
      )}
      {(coverage?.required ?? 0) > 0 && coverage?.available != null && (
        <p>Giữ được {coverage.available}/{coverage.required} căn cứ bắt buộc.</p>
      )}
      {coverage?.missing?.length ? <p>Căn cứ còn thiếu · {coverage.missing.join(", ")}</p> : null}
    </>
  );
}
