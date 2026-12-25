const timings: Record<string, string> = {
  normalize: "Chuẩn hóa câu hỏi",
  understand: "Hiểu đề",
  understanding: "Hiểu đề",
  interpretation: "Hiểu đề",
  packing: "Chọn căn cứ",
  replay: "Khôi phục lượt đã gửi",
  saving: "Lưu vào lịch sử",
  retrieval: "Truy xuất căn cứ",
  rag: "Truy xuất căn cứ",
  solver: "Giải bằng bộ quy tắc",
  generate: "Soạn lời giải",
  generation: "Soạn lời giải",
  model: "Soạn lời giải",
  llm: "Soạn lời giải",
  verify: "Kiểm tra bản nháp",
  verification: "Kiểm tra bản nháp",
  repair: "Yêu cầu sửa bản nháp",
  persist: "Lưu vào lịch sử",
};
const fallback: Record<string, string> = {
  unavailable: "Mô hình chưa sẵn sàng.",
  timeout: "Mô hình vượt thời gian chờ.",
  incomplete: "Mô hình gửi phản hồi chưa đầy đủ.",
  empty: "Mô hình không gửi lời giải.",
  rejected: "Bản nháp chưa đạt kiểm tra.",
  verification_failed: "Bản nháp chưa đạt kiểm tra.",
  insufficient_evidence: "Chưa có đủ căn cứ bắt buộc.",
};
const ownLabel = (labels: Record<string, string>, value: string) =>
  Object.prototype.hasOwnProperty.call(labels, value) ? labels[value] : undefined;
export const timeLabel = (stage: string) => ownLabel(timings, stage) ?? "Bước xử lý khác";
export const fallbackLabel = (reason: string) => ownLabel(fallback, reason) ?? "Bản trả lời chính chưa đạt.";
