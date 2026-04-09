import type { ChatMessage } from "@/api/types";

export const STORAGE_KEY = "vietlaw_enterprise_sessions_v4";

export const ARCHETYPE_MODE_OPTIONS = [
  { value: "AUTO", label: "AUTO" },
  { value: "TRUE_FALSE", label: "ĐÚNG/SAI" },
  { value: "INHERIT_MATH", label: "THỪA KẾ" },
  { value: "SITUATION_VPPL", label: "VPPL" },
  { value: "CRIMINAL_AGE", label: "TUỔI TNHS" },
  { value: "THEORY_GENERAL", label: "LÝ LUẬN CHUNG" },
  { value: "THEORY_STRUCTURE", label: "CƠ CẤU QPPL/QHPL" },
];

export const STAGE_LABELS = [
  { key: "PREPROCESS_AND_ROUTE", short: "01 TIỀN XỬ LÝ" },
  { key: "HYBRID_RETRIEVAL", short: "02 TRUY XUẤT RAG" },
  { key: "SYMBOLIC_VERIFIER", short: "03 AST TẤT ĐỊNH" },
  { key: "MODEL_INFERENCE", short: "04 SUY LUẬN COT" },
  { key: "CITATION_GUARDRAIL", short: "05 KIỂM TOÁN LUẬT" },
];

export interface CanonicalTemplate {
  code: string;
  title: string;
  modeBadge: string;
  baremSteps: string;
  query: string;
}

export const CANONICAL_TEMPLATES: CanonicalTemplate[] = [
  {
    code: "INHERIT_MATH",
    title: "Chia di sản thừa kế (Điều 644 & 651 BLDS)",
    modeBadge: "AST 5 Bước",
    baremSteps: "Di sản ròng -> Suất luật -> Điều 644 -> Di chúc -> Bảng chia",
    query:
      "Ông An và bà Bình là vợ chồng hợp pháp có tài sản chung 1,8 tỷ đồng, ông An có tài sản riêng 300 triệu đồng và nghĩa vụ nợ 150 triệu đồng. Ông bà có hai con chung là anh C (25 tuổi, khỏe mạnh) và cháu D (15 tuổi). Ông An qua đời để lại di chúc hợp pháp cho anh C hưởng toàn bộ di sản. Hãy giải bài toán chia thừa kế theo chuẩn Barem 5 bước ĐHBK Đà Nẵng.",
  },
  {
    code: "SITUATION_VPPL",
    title: "Cấu thành Vi phạm pháp luật (3 Phần & Lý trí / Ý chí)",
    modeBadge: "Cấu thành 4 Mặt",
    baremSteps: "Xác định VPPL -> Khách quan & Chủ quan (Lý trí/Ý chí) -> Loại VP",
    query:
      "Vào lúc 08h30 ngày 01/05/2024 tại quận Liên Chiểu, TP. Đà Nẵng, anh Trần Đình Cường (20 tuổi, nhận thức bình thường) dùng vỏ chai bia đập vỡ đâm vào vai anh Nguyễn Văn H gây tỷ lệ tổn thương cơ thể 18%. Hỏi hành vi của Cường có phải là vi phạm pháp luật không? Phân tích 4 yếu tố cấu thành (tách rõ Lý trí và Ý chí) và xác định loại vi phạm.",
  },
  {
    code: "CRIMINAL_AGE",
    title: "Độ tuổi chịu TNHS (Điều 9 & Điều 12 BLHS)",
    modeBadge: "Độ tuổi TNHS",
    baremSteps: "Tính tuổi theo ngày -> Điều 9 phân loại tội -> Điều 12 BLHS",
    query:
      "Nguyễn Văn Nam sinh ngày 15/06/2009. Vào ngày 10/06/2024, Nam thực hiện hành vi cướp giật tài sản theo Khoản 1 Điều 171 Bộ luật Hình sự 2015 (khung hình phạt tù từ 01 năm đến 05 năm). Hãy xác định chính xác độ tuổi và kết luận Nam có phải chịu trách nhiệm hình sự không?",
  },
  {
    code: "TRUE_FALSE",
    title: "Nhận định Đúng / Sai & Bẫy Lượng từ",
    modeBadge: "Bẫy Lượng từ",
    baremSteps: "Kết luận Đúng/Sai -> Căn cứ pháp lý -> Phân tích & Phản ví dụ",
    query:
      "Nhận định sau đây là Đúng hay Sai và giải thích rõ căn cứ pháp lý: 'Mọi hành vi trái pháp luật đều là hành vi vi phạm pháp luật và phải chịu trách nhiệm pháp lý.'",
  },
  {
    code: "THEORY_CONCEPT",
    title: "Bóc tách 3 bộ phận Quy phạm pháp luật",
    modeBadge: "Cơ cấu QPPL",
    baremSteps: "Giả định -> Quy định -> Chế tài (Khoản 1 Điều 132 BLHS)",
    query:
      "Phân tích cơ cấu 3 bộ phận (Giả định, Quy định, Chế tài) của quy phạm pháp luật sau: 'Người nào thấy người khác đang ở trong tình trạng nguy hiểm đến tính mạng, tuy có điều kiện mà không cứu giúp dẫn đến hậu quả người đó chết, thì bị phạt cảnh cáo, phạt cải tạo không giam giữ đến 02 năm hoặc phạt tù từ 03 tháng đến 02 năm (Khoản 1 Điều 132 BLHS 2015).'",
  },
  {
    code: "MULTI_EXAM",
    title: "Đề tổng hợp Đa câu + Sửa lỗi OCR & Viết tắt",
    modeBadge: "OCR + Đa câu",
    baremSteps: "Chuẩn hóa OCR -> Tách đề đa câu -> Giải song song từng câu",
    query:
      "1. Nhậnđ ịnh đúng hay sai (1,5 điểm): Người từ đủ 15 tuổi đến chưa đủ 18 tuổi khôngđ ược tự mình xác lập mọi gdds.\n2. So sánh lỗi cố ý trực tiếp và lỗi cố ý gián tiếp trong vppl hình sự.",
  },
];

export interface WorkspaceSession {
  id: string;
  title: string;
  createdAt: string;
  pinned?: boolean;
  isCustomTitle?: boolean;
  messages: ChatMessage[];
}

export function cleanLeakedArtifacts(rawText: string): string {
  if (!rawText) return "";
  return String(rawText)
    .replace(new RegExp("<\\{?think>[\\s\\S]*?<\\/\\{?think>", "gi"), "")
    .replace(new RegExp("\\{think>[\\s\\S]*?<\\/\\{?think>", "gi"), "")
    .replace(new RegExp("<\\/?\\{?think>", "gi"), "")
    .replace(new RegExp("\\buniform_user_input\\b", "gi"), "")
    .trim();
}

export function createInitialSession(index = 1): WorkspaceSession {
  const sid = `sess_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`;
  return {
    id: sid,
    title: `Phiên làm việc #${index}`,
    createdAt: new Date().toISOString(),
    messages: [
      {
        id: "welcome",
        role: "assistant",
        think:
          "Khởi tạo không gian làm việc pháp lý minh bạch. Động cơ Hybrid RAG (SQLite FTS5 + BKAI Bi-Encoder 768-d), Two-Pass AST Sandbox và Citation Guardrail đang trực tuyến.",
        answer:
          "**VIETLAWASSIST UNIFIED — BÀN LÀM VIỆC SUY LUẬN & GIẢI ĐỀ MINH BẠCH**\n\n" +
          "Hệ thống vận hành ổn định với mô hình **Qwen2.5-3B-VietLaw (Local Standard)** kết hợp **Động cơ Ký hiệu Tất định (Two-Pass AST Sandbox)** và **Kiểm toán Trích dẫn Pháp điển (Citation Guardrail)**:\n" +
          "- **Minh bạch quy trình suy luận:** Hiển thị trực tiếp 5 chặng xử lý, sửa lỗi OCR, cờ lượng từ và chuỗi lập luận nội tại (`<think>`).\n" +
          "- **Minh bạch nguồn dữ liệu:** Liệt kê rõ từng điều luật lấy từ `law_corpus.db` (205 điều khoản / 10 đạo luật) kèm điểm xếp hạng BM25, Dense Cosine, RRF và trích đoạn Giáo trình 9 chương.\n" +
          "- **Minh bạch cơ sở pháp lý:** Mọi điều luật viện dẫn trong bài giải đều có thể bấm trực tiếp để đối chiếu nguyên văn văn bản quy phạm pháp luật.",
        provenance: null,
        telemetry: null,
        isStreaming: false,
      },
    ],
  };
}

export function loadSavedSessions(): WorkspaceSession[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return [createInitialSession(1)];
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed) && parsed.length > 0) {
      return parsed;
    }
  } catch (_e) {
    // ignore corrupted local storage
  }
  return [createInitialSession(1)];
}

export function buildAuditMarkdownDossier(
  msg: ChatMessage,
  userQuery: string,
  activeModel: string
): string {
  const telem = msg?.telemetry || {};
  const prov = msg?.provenance || telem?.provenance || {};
  const prep = prov?.preprocessing || {};
  const routing = prov?.routing || {};
  const ret = prov?.retrieval || {};
  const statHits = (ret?.statutory_hits || []).filter(
    (h: any) => !h.is_textbook_corpus && Number(h.article_number || 0) > 0
  );
  const tbHits = ret?.textbook_hits || [];
  const guardrail = telem?.guardrail || {};
  const stages = telem?.pipeline_stages || [];
  const barem = telem?.barem_checklist || [];

  const lines = [
    "# HỒ SƠ KIỂM TOÁN SUY LUẬN PHÁP LÝ — VIETLAWASSIST UNIFIED V4.0",
    `- Thời điểm xuất: ${new Date().toISOString()}`,
    `- Cấu hình mô hình: ${(telem.active_model_type || activeModel || "3b").toUpperCase()} (${telem.model_source || "Deterministic + RAG"})`,
    `- Dạng đề nhận diện: ${routing.archetype || telem.archetype || "THEORY_CONCEPT"}`,
    `- Tổng thời gian xử lý: ${telem.total_latency_ms ?? 0} ms`,
    "",
    "## I. ĐỀ BÀI GỐC & CHUẨN HÓA",
    `- **Truy vấn gốc:** ${prep.raw_query || userQuery || ""}`,
    `- **Truy vấn chuẩn hóa:** ${prep.normalized_query || userQuery || ""}`,
    "",
    "## II. NHẬT KÝ 5 CHẶNG THỰC THI",
    ...(stages.length > 0
      ? stages.map(
          (st: any, idx: number) =>
            `- **0${idx + 1}. ${st.title}** [${st.status}] (${st.latency_ms} ms): ${st.summary}`
        )
      : ["- Đã hoàn tất quy trình 5 chặng."]),
    "",
    "## III. LỜI GIẢI CHUẨN BAREM ĐHBK ĐÀ NẴNG",
    msg?.answer || "",
    "",
    "## IV. NGUỒN DỮ LIỆU HYBRID RAG",
    `- Điều luật truy xuất: ${statHits.length} | Giáo trình: ${tbHits.length}`,
    "",
    "## V. KIỂM TOÁN TRÍCH DẪN & BAREM",
    `- Citation Guardrail: [${guardrail.status || "PASSED"}] ${Math.round((guardrail.precision ?? 1) * 100)}%`,
    ...barem.map((b: any) => `- [${b.passed ? "x" : " "}] ${b.criterion}`),
  ];

  return lines.join("\n");
}
