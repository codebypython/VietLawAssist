import type { Turn } from "@/context/history";
const status: Record<string, string> = {
  VERIFIED: "Đã kiểm chứng kết quả",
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
function Table({ rows }: { rows?: Record<string, unknown>[] }) {
  if (!rows?.length) return null;
  const keys = [...new Set(rows.flatMap(Object.keys))];
  return (
    <div className="table-scroll" role="region" aria-label="Bảng kiểm chứng" tabIndex={0}>
      <table>
        <thead>
          <tr>
            {keys.map((k) => (
              <th scope="col" key={k}>
                {columns[k] ?? k}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {keys.map((k) => (
                <td key={k}>
                  {r[k] === true ? "Có" : r[k] === false ? "Không" : String(r[k] ?? "—")}
                </td>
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
  const calculation = p?.verified_parts?.symbolic_calculation;
  return (
    <>
      {a && (
        <section className="proof">
          <h3 className={a.status === "VERIFIED" ? "good" : "caution"}>
            {status[a.status ?? ""] ?? "Kết quả kiểm tra"}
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
      )}
      {m && (
        <details className="technical">
          <summary>Chi tiết xử lý</summary>
          <dl>
            <dt>Dạng bài</dt>
            <dd>{m.mode || p?.mode || t.mode}</dd>
            <dt>Nguồn lời đáp</dt>
            <dd>{m.answer_source || p?.answer_source || "Chưa rõ"}</dd>
            <dt>Trạng thái</dt>
            <dd>{m.outcome || "Chưa rõ"}</dd>
            <dt>Phép tính</dt>
            <dd>
              {calculation === "complete"
                ? "Đủ bước"
                : calculation === "partial"
                  ? "Một phần"
                  : "Không có thông tin"}
            </dd>
            {m.total_ms != null && (
              <>
                <dt>Thời gian</dt>
                <dd>{m.total_ms} ms</dd>
              </>
            )}
          </dl>
        </details>
      )}
    </>
  );
}
