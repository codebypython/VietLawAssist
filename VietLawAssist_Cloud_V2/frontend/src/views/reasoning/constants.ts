import type { ChatMessage } from "@/api/types";

export const STORAGE_KEY = "vietlaw_cloud_v2_sessions";

export const ARCHETYPE_MODE_OPTIONS = [
  { value: "AUTO", label: "AUTO (Tự động định tuyến)", shortLabel: "AUTO" },
  { value: "QPPL_STRUCTURE", label: "QPPL_STRUCTURE — Cơ cấu Quy phạm pháp luật", shortLabel: "Cơ cấu QPPL" },
  { value: "QHPL_STRUCTURE", label: "QHPL_STRUCTURE — Cơ cấu Quan hệ pháp luật", shortLabel: "Cơ cấu QHPL" },
  { value: "VPPL_ELEMENTS", label: "VPPL_ELEMENTS — Cấu thành Vi phạm pháp luật", shortLabel: "Cấu thành VPPL" },
  { value: "CIVIL_INHERIT", label: "CIVIL_INHERIT — Chia thừa kế (5 bước)", shortLabel: "Thừa kế 5 bước" },
  { value: "CRIMINAL_AGE", label: "CRIMINAL_AGE — Độ tuổi chịu TNHS", shortLabel: "Tuổi TNHS" },
  { value: "TRUE_FALSE", label: "TRUE_FALSE — Nhận định Đúng / Sai", shortLabel: "Đúng / Sai" },
  { value: "GENERAL_THEORY", label: "GENERAL_THEORY — Lý luận chung", shortLabel: "Lý luận chung" },
  { value: "FREE_CHAT", label: "FREE_CHAT — Hỏi đáp tự do (T=0.4)", shortLabel: "Hỏi đáp tự do" },
];

export const STAGE_LABELS = [
  { key: "PREPROCESS_AND_ROUTE", short: "01 TIỀN XỬ LÝ" },
  { key: "HYBRID_RETRIEVAL", short: "02 RAG V2 BGE-M3" },
  { key: "SYMBOLIC_VERIFIER", short: "03 SYMBOLIC ANCHOR" },
  { key: "MODEL_INFERENCE", short: "04 CLOUD LLM" },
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
    code: "CIVIL_INHERIT",
    title: "Chia di sản thừa kế (Điều 644 & 651 BLDS)",
    modeBadge: "Fraction + Hamilton",
    baremSteps: "Di sản ròng -> Suất luật -> Điều 644 -> Di chúc -> Bảng chia",
    query:
      "Ông An và bà Bình là vợ chồng hợp pháp có tài sản chung 1,8 tỷ đồng, ông An có tài sản riêng 300 triệu đồng và nghĩa vụ nợ 150 triệu đồng. Ông bà có hai con chung là anh C (25 tuổi, khỏe mạnh) và cháu D (15 tuổi). Ông An qua đời để lại di chúc hợp pháp cho anh C hưởng toàn bộ di sản. Hãy giải bài toán chia thừa kế theo chuẩn Barem 5 bước ĐHBK Đà Nẵng.",
  },
  {
    code: "VPPL_ELEMENTS",
    title: "Cấu thành Vi phạm pháp luật (3 Phần & Lý trí / Ý chí)",
    modeBadge: "Cấu thành 4 Mặt",
    baremSteps: "Xác định VPPL -> Khách quan & Chủ quan (Lý trí/Ý chí) -> Loại VP",
    query:
      "Vào lúc 08h30 ngày 01/05/2024 tại quận Liên Chiểu, TP. Đà Nẵng, anh Trần Đình Cường (20 tuổi, nhận thức bình thường) dùng vỏ chai bia đập vỡ đâm vào vai anh Nguyễn Văn H gây tỷ lệ tổn thương cơ thể 18%. Hỏi hành vi của Cường có phải là vi phạm pháp luật không? Phân tích 4 yếu tố cấu thành (tách rõ Lý trí và Ý chí) và xác định loại vi phạm.",
  },
  {
    code: "CRIMINAL_AGE",
    title: "Độ tuổi chịu TNHS (Điều 9 & Điều 12 BLHS)",
    modeBadge: "Art. 12(2) + 417",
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
    code: "QPPL_STRUCTURE",
    title: "Bóc tách 3 bộ phận Quy phạm pháp luật",
    modeBadge: "Cơ cấu QPPL",
    baremSteps: "Giả định -> Quy định -> Chế tài (Khoản 1 Điều 132 BLHS)",
    query:
      "Phân tích cơ cấu 3 bộ phận (Giả định, Quy định, Chế tài) của quy phạm pháp luật sau: 'Người nào thấy người khác đang ở trong tình trạng nguy hiểm đến tính mạng, tuy có điều kiện mà không cứu giúp dẫn đến hậu quả người đó chết, thì bị phạt cảnh cáo, phạt cải tạo không giam giữ đến 02 năm hoặc phạt tù từ 03 tháng đến 02 năm (Khoản 1 Điều 132 BLHS 2015).'",
  },
  {
    code: "QHPL_STRUCTURE",
    title: "Cơ cấu Quan hệ pháp luật & Năng lực chủ thể",
    modeBadge: "Cơ cấu QHPL",
    baremSteps: "Chủ thể (NLPL/NLHV) -> Nội dung (Quyền/Nghĩa vụ) -> Khách thể",
    query:
      "Phân tích cơ cấu Quan hệ pháp luật (Chủ thể, Nội dung, Khách thể) trong giao dịch mua bán xe máy giữa anh A (24 tuổi, năng lực hành vi đầy đủ) và chị B (22 tuổi, năng lực hành vi đầy đủ).",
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
          "Khởi tạo VietLawAssist Cloud V2. RAG V2 (Exact + FTS5 + BGE-M3 + bge-reranker-v2-m3 + Abstain Gate) và Neuro-Symbolic V2 (Fraction + Hamilton + Art. 12(2)) sẵn sàng.",
        answer:
          "**VIETLAWASSIST CLOUD V2 — BÀN LÀM VIỆC SUY LUẬN & GIẢI ĐỀ CHUẨN BAREM**\n\n" +
          "Kiến trúc Hybrid Master V2 kết hợp **Cloud LLM (vLLM / llama-server)** với **RAG V2 (250 điều luật + 71 trích đoạn giáo trình)** và **Động cơ Ký hiệu Tất định V2**:\n" +
          "- **Định tuyến 8 chế độ Barem ĐHBK Đà Nẵng:** Hỗ trợ `AUTO` cùng 8 chế độ chuyên biệt (`QPPL_STRUCTURE`, `QHPL_STRUCTURE`, `VPPL_ELEMENTS`, `CIVIL_INHERIT`, `CRIMINAL_AGE`, `TRUE_FALSE`, `GENERAL_THEORY`, `FREE_CHAT`).\n" +
          "- **Symbolic Anchor trước token đầu:** Khóa kết luận và bảng số học phân số chính xác trước khi stream câu trả lời.\n" +
          "- **Thu thập phản hồi (Data Flywheel):** Đánh dấu câu trả lời hữu ích hoặc báo lỗi trực tiếp vào `sessions.db`.",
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
  const prov = msg?.provenance || msg?.telemetry?.provenance;
  const hits = prov?.statutory_hits || prov?.retrieval?.statutory_hits || [];
  const lines = [
    "# VIETLAWASSIST CLOUD V2 — HỒ SƠ KIỂM TOÁN BÀI GIẢI",
    "",
    `- **Thời điểm xuất:** ${new Date().toLocaleString("vi-VN")}`,
    `- **Mô hình suy luận:** ${(activeModel || "cloud-v2").toUpperCase()}`,
    `- **Chế độ Barem:** ${prov?.mode || prov?.routing?.archetype || "AUTO"}`,
    `- **Corpus SHA256:** ${prov?.corpus_sha256 || "N/A"}`,
    "",
    "## 1. Đề bài / Truy vấn gốc",
    userQuery || "(Không rõ)",
    "",
  ];
  if (msg.symbolicAnchor) {
    lines.push("## 2. Symbolic Anchor (Tất định)", `- **Kết luận:** ${msg.symbolicAnchor.verdict}`, "");
  }
  if (msg.think) {
    lines.push("## 3. Chuỗi lập luận nội tại (<think>)", msg.think, "");
  }
  lines.push("## 4. Bài giải chính thức", msg.answer || "", "", "## 5. Căn cứ pháp lý đã truy xuất");
  hits.forEach((h: any, idx: number) => {
    lines.push(
      `${idx + 1}. **${h.title || h.article_id}** (${h.law_code || h.doc_type}) — RRF: ${Number(h.rrf_score || 0).toFixed(4)}`
    );
  });
  return lines.join("\n");
}
