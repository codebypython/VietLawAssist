import {
  BookOpen,
  Calculator,
  CalendarDays,
  CheckCheck,
  Columns2,
  FileText,
  Scale,
  UsersRound,
} from "lucide-react";

export const examples = [
  {
    title: "Đúng / Sai",
    hint: "Nhận định và giải thích",
    icon: CheckCheck,
    theme: "blue",
    mode: "TRUE_FALSE",
    query:
      "Đúng hay sai? Mọi quan hệ xã hội đều là quan hệ pháp luật. Giải thích và nêu phản ví dụ.",
  },
  {
    title: "So sánh",
    hint: "Đối chiếu theo tiêu chí",
    icon: Columns2,
    theme: "indigo",
    mode: "AUTO",
    query: "So sánh quy phạm pháp luật và quan hệ pháp luật theo bản chất, phạm vi và ví dụ.",
  },
  {
    title: "Lý thuyết",
    hint: "Khái niệm và ví dụ",
    icon: BookOpen,
    theme: "green",
    mode: "GENERAL_THEORY",
    query: "Giải thích khái niệm quy phạm pháp luật, ý nghĩa và ví dụ minh họa.",
  },
  {
    title: "Quan hệ pháp luật",
    hint: "Chủ thể và nội dung",
    icon: UsersRound,
    theme: "amber",
    mode: "QHPL_STRUCTURE",
    query:
      "A và B giao kết hợp đồng thuê nhà hợp pháp. Phân tích chủ thể, khách thể, nội dung và sự kiện làm phát sinh quan hệ pháp luật này.",
  },
  {
    title: "Vi phạm pháp luật",
    hint: "Bốn yếu tố cấu thành",
    icon: Scale,
    theme: "rose",
    mode: "VPPL_ELEMENTS",
    query:
      "Một người làm hư hỏng tài sản của người khác. Cần làm rõ những gì để xác định có vi phạm pháp luật hay không? Phân tích bốn yếu tố cấu thành và loại vi phạm.",
  },
  {
    title: "Quy phạm pháp luật",
    hint: "Phân tích cấu trúc",
    icon: FileText,
    theme: "teal",
    mode: "QPPL_STRUCTURE",
    query:
      "Phân tích giả định, quy định và chế tài của quy phạm về điều kiện có hiệu lực của giao dịch tại Điều 117 Bộ luật Dân sự 2015.",
  },
  {
    title: "Chia thừa kế",
    hint: "Di sản và phần hưởng",
    icon: Calculator,
    theme: "blue",
    mode: "CIVIL_INHERIT",
    query:
      "Ông An chết không để lại di chúc, có tài sản riêng 600 triệu đồng và nợ riêng 60 triệu đồng. Hàng thừa kế thứ nhất chỉ có hai con đã thành niên, đều đủ điều kiện nhận di sản. Hãy chia thừa kế theo pháp luật.",
  },
  {
    title: "Tuổi chịu TNHS",
    hint: "Độ tuổi và tội danh",
    icon: CalendarDays,
    theme: "indigo",
    mode: "CRIMINAL_AGE",
    query:
      "A sinh ngày 12/05/2008, thực hiện hành vi trộm cắp tài sản ngày 12/05/2024 theo khoản 1 Điều 173 BLHS, mức cao nhất của khung hình phạt là 3 năm tù. Xác định tuổi, phân loại tội phạm và xét điều kiện tuổi chịu TNHS.",
  },
];
export const modes: Record<string, string> = {
  AUTO: "Tự động (AUTO)",
  ...Object.fromEntries(examples.filter((x) => x.mode !== "AUTO").map((x) => [x.mode, x.title])),
  FREE_CHAT: "Hỏi đáp tự do",
};
export function focusEditor() {
  requestAnimationFrame(() => document.getElementById("workspace-composer-input")?.focus());
}
