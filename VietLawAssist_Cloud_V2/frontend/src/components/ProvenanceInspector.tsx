import { answerOrigin, evidenceOnly, sourceMismatch } from "@/context/answer-origin";
import { fallbackLabel, timeLabel } from "@/views/reasoning/v3-labels";
import { isStatement, verifiedRule } from "@/context/evidence";
import { AnswerSection } from "@/views/reasoning/AnswerSections";
import { modes } from "@/views/reasoning/constants";
import { sanitizeDisplayText } from "@/lib/displayLabels";
import type { Turn } from "@/context/history";
const status: Record<string, string> = {
  VERIFIED: "Đã kiểm tra theo dữ kiện",
  CONDITIONAL: "Kết quả có điều kiện",
  PARTIAL_EXTRACTION: "Chỉ xác định được một phần",
};
const columns: Record<string, string> = {
  name: "Họ tên",
  forced_heir_644_topup_vnd: "Bổ sung theo Điều 644 (đồng)",
  in_art_12_clause_2_catalog: "Thuộc danh mục khoản 2 Điều 12",
  estate_owner: "Người để lại di sản",
  heir: "Người hưởng",
  heir_name: "Người hưởng",
  amount_vnd: "Số tiền (đồng)",
  relation: "Quan hệ",
  share: "Phần hưởng",
  subject_name: "Chủ thể",
  age_years: "Tuổi",
  article_number: "Điều",
  reason: "Căn cứ",
  clause_number: "Khoản",
  exact_fraction: "Tỷ lệ",
  heir_id: "Mã người hưởng",
  age_requirement_met: "Đạt điều kiện tuổi",
  liable_for_criminal_responsibility: "Điều kiện tuổi theo kết quả trả về",
  assessment_scope: "Phạm vi",
  max_penalty_years: "Mức tối đa (năm)",
  art_417_applied: "Áp dụng Điều 417",
  art_417_rule: "Quy tắc Điều 417",
  severity_resolved: "Phân loại",
  source_clause_path: "Vị trí căn cứ",
  maximum_label: "Mức tối đa",
};
const labels: Record<string, string> = {
  age_requirement_only: "Chỉ xét điều kiện tuổi",
  LESS_SERIOUS: "Ít nghiêm trọng",
  SERIOUS: "Nghiêm trọng",
  VERY_SERIOUS: "Rất nghiêm trọng",
  EXTREMELY_SERIOUS: "Đặc biệt nghiêm trọng",
  SPOUSE: "Vợ hoặc chồng",
  CHILD: "Con",
  FATHER: "Cha",
  MOTHER: "Mẹ",
  GRANDCHILD_REPRESENTATION: "Cháu thừa kế thế vị",
  OTHER_WILL_BENEFICIARY: "Người hưởng theo di chúc",
  retrieval_abstain: "Chưa đủ căn cứ",
  unavailable: "Chưa có lời đáp",
  answer: "Đã nhận phản hồi",
  error: "Lỗi xử lý",
  fallback: "Cần đối chiếu",
  clarification: "Cần thêm dữ kiện",
  abstain: "Chưa thể kết luận",
  truncated: "Bị gián đoạn",
  empty: "Chưa có nội dung",
};
function cell(v: unknown, key: string) {
  // Keep the solver's thousands separator in both displayed tables.
  if (key.endsWith("_vnd") && typeof v === "number" && Number.isSafeInteger(v))
    return v.toLocaleString("en-US");
  if (v === true) return "Có";
  if (v === false) return "Không";
  const value = String(v ?? "—");
  return labels[value] || (/^[a-z_]+_[a-z_]+$/i.test(value) ? "Chưa có diễn giải" : value);
}
function Table({ rows }: { rows?: Record<string, unknown>[] }) {
  if (!rows?.length) return null;
  // An internal ID is useful only when it is the sole way to identify a row.
  const named = rows.every((row) =>
    [row.heir_name, row.heir, row.name].some((name) => typeof name === "string" && name.trim()),
  );
  const keys = [...new Set(rows.flatMap(Object.keys))].filter((key) => key !== "heir_id" || !named);
  return (
    <div className="table-scroll" role="region" aria-label="Bảng kiểm chứng" tabIndex={0}>
      <table>
        <thead>
          <tr>
            {keys.map((k) => (
              <th scope="col" key={k}>
                {columns[k] ?? sanitizeDisplayText(k, "Thông tin bổ sung")}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {keys.map((k) => (
                <td key={k}>{cell(r[k], k)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
export default function ProvenanceInspector({ turn: t }: { turn: Turn }) {
  const a = t.anchor,
    m = t.telemetry,
    p = t.provenance;
  const modelRevision = m?.model_revision ?? p?.model_revision;
  const adapter = m?.adapter_id === null ? null : m?.adapter_id ?? p?.adapter_id;
  const stages = m?.stage_timings_ms ?? p?.stage_timings_ms;
  const repaired = m?.repaired ?? p?.repaired;
  const fallback = m?.fallback_reason ?? p?.fallback_reason;
  const calculation = p?.verified_parts?.symbolic_calculation;
  const uncertain =
    (calculation === "complete" && !verifiedRule(t)) ||
    (a?.status === "VERIFIED" && (t.state !== "done" || (m?.outcome && m.outcome !== "answer")));
  return (
    <>
      {a && (
        <AnswerSection title="Bảng kiểm chứng số liệu & dữ kiện" noExport>
          <section className="proof">
            <h3 className={a.status === "VERIFIED" && !uncertain ? "good" : "caution"}>
              {uncertain
                ? "Cần kiểm tra lại kết quả"
                : (status[a.status ?? ""] ?? "Kết quả kiểm tra")}
            </h3>
            <p className="prose-text">{a.verdict}</p>
            {a.assumptions?.map((v, i) => (
              <p key={i}>• {v}</p>
            ))}
            {a.mode === "CRIMINAL_AGE" && <p>Đối chiếu điều kiện tuổi theo dữ kiện của đề.</p>}
            {!!a.arithmetic_steps?.length && (
              <details>
                <summary>Các bước tính do máy chủ cung cấp</summary>
                {a.arithmetic_steps.map((line, i) => (
                  <p className="prose-text" key={i}>
                    {line}
                  </p>
                ))}
              </details>
            )}
            {a.scenarios?.length ? (
              a.scenarios.map((s, i) => (
                <div key={i}>
                  <strong>{s.condition}</strong>
                  <Table rows={s.structured_table} />
                </div>
              ))
            ) : (
              <Table rows={a.structured_table} />
            )}
            {a.state_escheat_622_vnd != null && (
              <p>Phần thuộc Nhà nước · {a.state_escheat_622_vnd.toLocaleString("vi-VN")} đồng</p>
            )}
            {!!a.citations?.length && <p className="sub">{a.citations.join(" · ")}</p>}
          </section>
        </AnswerSection>
      )}
      {m && (
        <details className={p?.interpretation || m.interpretation || p?.evidence_coverage || m.evidence_coverage
          ? "technical answer-section" : "technical"} data-no-export>
          <summary>Chi tiết xử lý</summary>
          <dl>
            <dt>Dạng bài</dt>
            <dd>{modes[m.mode || p?.mode || t.mode] || "Pháp luật đại cương"}</dd>
            <dt>Nguồn lời đáp</dt>
            <dd>{answerOrigin(t) ?? labels[m.outcome || ""] ?? "Chưa rõ"}</dd>
            {(m.model_attempted ?? p?.model_attempted) != null && (
              <>
                <dt>Yêu cầu mô hình soạn bài</dt>
                <dd>{(m.model_attempted ?? p?.model_attempted) ? "Đã gửi" : "Không gửi"}</dd>
              </>
            )}
            <dt>Trạng thái</dt>
            <dd>
              {evidenceOnly(t)
                ? "Chưa có kết luận"
                : sourceMismatch(t)
                  ? "Cần đối chiếu"
                  : labels[m.outcome || ""] || "Chưa rõ"}
            </dd>
            <dt>{isStatement(t) ? "Kiểm tra nhận định" : "Phép tính"}</dt>
            <dd>
              {uncertain
                ? "Cần kiểm tra lại"
                : calculation === "complete"
                  ? "Đủ bước"
                  : calculation === "partial"
                    ? "Một phần"
                    : "Không có thông tin"}
            </dd>
            {modelRevision && <><dt>Phiên bản mô hình</dt><dd>{modelRevision}</dd></>}
            {(adapter || (adapter === null && modelRevision)) && (
              <><dt>Bản tinh chỉnh</dt><dd>{adapter ? "Bản chuyên biệt pháp lý" : "Mô hình tiêu chuẩn"}</dd></>
            )}
            {repaired != null && (
              <><dt>Bản sửa được chấp nhận</dt><dd>{repaired ? "Có" : "Không"}</dd></>
            )}
            {fallback && <><dt>Lý do dùng phương án dự phòng</dt><dd>{fallbackLabel(fallback)}</dd></>}
            {stages && Object.entries(stages).map(([stage, ms]) => (
              <div className="stage-timing" key={stage}>
                <dt>{timeLabel(stage)}</dt>
                <dd>{(ms / 1000).toLocaleString("vi-VN", { maximumFractionDigits: 3 })} giây</dd>
              </div>
            ))}
            {m.model_queue_ms != null && (
              <>
                <dt>Chờ tại VietLaw</dt>
                <dd>
                  {(m.model_queue_ms / 1000).toLocaleString("vi-VN", { maximumFractionDigits: 2 })}{" "}
                  giây
                </dd>
              </>
            )}
            {m.total_ms != null && (
              <>
                <dt>Thời gian</dt>
                <dd>
                  {(m.total_ms / 1000).toLocaleString("vi-VN", { maximumFractionDigits: 2 })} giây
                </dd>
              </>
            )}
          </dl>
        </details>
      )}
    </>
  );
}
