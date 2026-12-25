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
    statute: {
      hint: "Hình thức giao dịch",
      mode: "TRUE_FALSE",
      query:
        "Đúng hay sai? Mọi giao dịch dân sự đều phải được lập thành văn bản. Giải thích và nêu một phản ví dụ.",
    },
    title: "Đúng / Sai",
    hint: "Nhận định và giải thích",
    icon: CheckCheck,
    theme: "blue",
    mode: "TRUE_FALSE",
    query:
      "Đúng hay sai? Mọi quan hệ xã hội đều là quan hệ pháp luật. Giải thích và nêu phản ví dụ.",
  },
  {
    statute: {
      hint: "Vay và mượn tài sản",
      mode: "AUTO",
      query: "So sánh hợp đồng vay tài sản và hợp đồng mượn tài sản.",
    },
    title: "So sánh",
    hint: "Đối chiếu theo tiêu chí",
    icon: Columns2,
    theme: "indigo",
    mode: "AUTO",
    query: "So sánh quy phạm pháp luật và quan hệ pháp luật theo bản chất, phạm vi và ví dụ.",
  },
  {
    statute: {
      hint: "Giao dịch dân sự",
      mode: "GENERAL_THEORY",
      query: "Theo Điều 116 BLDS 2015, giao dịch dân sự là gì?",
    },
    title: "Lý thuyết",
    hint: "Khái niệm và ví dụ",
    icon: BookOpen,
    theme: "green",
    mode: "GENERAL_THEORY",
    query: "Giải thích khái niệm quy phạm pháp luật, ý nghĩa và ví dụ minh họa.",
  },
  {
    statute: {
      hint: "Gửi giữ xe đạp",
      mode: "QHPL_STRUCTURE",
      query:
        "Lan thuê Huy bảo quản chiếc xe đạp trong một ngày. Lan đã giao xe cho Huy để bảo quản, tiền công 30.000 đồng. Huy phải trả lại chính chiếc xe đạp khi hết hạn. Phân tích các yếu tố của quan hệ pháp luật này.",
    },
    title: "Quan hệ pháp luật",
    hint: "Chủ thể và nội dung",
    icon: UsersRound,
    theme: "amber",
    mode: "QHPL_STRUCTURE",
    query:
      "A và B giao kết hợp đồng thuê nhà hợp pháp. Phân tích chủ thể, khách thể, nội dung và sự kiện làm phát sinh quan hệ pháp luật này.",
  },
  {
    statute: {
      hint: "Trộm cắp tài sản",
      mode: "VPPL_ELEMENTS",
      query:
        "An 20 tuổi, có đầy đủ khả năng nhận thức và điều khiển hành vi, lén lút lấy xe đạp của chị Mai trị giá 4 triệu đồng và mang xe ra khỏi sự quản lý của chị Mai để chiếm đoạt. Phân tích cấu thành vi phạm pháp luật theo Điều 12 và Điều 173 BLHS.",
    },
    title: "Vi phạm pháp luật",
    hint: "Bốn yếu tố cấu thành",
    icon: Scale,
    theme: "rose",
    mode: "VPPL_ELEMENTS",
    query:
      "Một người làm hư hỏng tài sản của người khác. Cần làm rõ những gì để xác định có vi phạm pháp luật hay không? Phân tích bốn yếu tố cấu thành và loại vi phạm.",
  },
  {
    statute: {
      hint: "Chiếm hữu ngay tình",
      mode: "AUTO",
      query: "Phân tích giả định, quy định và chế tài của quy phạm tại Điều 180 BLDS 2015.",
    },
    title: "Quy phạm pháp luật",
    hint: "Phân tích cấu trúc",
    icon: FileText,
    theme: "teal",
    mode: "QPPL_STRUCTURE",
    query:
      "Phân tích giả định, quy định và chế tài của quy phạm về điều kiện có hiệu lực của giao dịch tại Điều 117 Bộ luật Dân sự 2015.",
  },
  {
    statute: {
      hint: "Chia di sản sau trả nợ",
      mode: "CIVIL_INHERIT",
      query:
        "Bà Bình chết không để lại di chúc, có tài sản riêng 840 triệu đồng và nợ riêng 40 triệu đồng. Hàng thừa kế thứ nhất chỉ có hai con đã thành niên, đều đủ điều kiện nhận di sản. Hãy chia thừa kế theo pháp luật.",
    },
    title: "Chia thừa kế",
    hint: "Di sản và phần hưởng",
    icon: Calculator,
    theme: "blue",
    mode: "CIVIL_INHERIT",
    query:
      "Ông An chết không để lại di chúc, có tài sản riêng 600 triệu đồng và nợ riêng 60 triệu đồng. Hàng thừa kế thứ nhất chỉ có hai con đã thành niên, đều đủ điều kiện nhận di sản. Hãy chia thừa kế theo pháp luật.",
  },
  {
    statute: {
      hint: "Mốc tuổi và khung phạt",
      mode: "CRIMINAL_AGE",
      query:
        "A sinh ngày 12/05/2009, thực hiện hành vi trộm cắp tài sản ngày 12/06/2024 theo khoản 1 Điều 173 BLHS, mức cao nhất của khung hình phạt là 3 năm tù. Xác định tuổi, phân loại tội phạm và xét điều kiện tuổi chịu TNHS.",
    },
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
  AUTO: "Tự động nhận diện",
  ...Object.fromEntries(examples.filter((x) => x.mode !== "AUTO").map((x) => [x.mode, x.title])),
  FREE_CHAT: "Hỏi đáp tự do",
};
export function focusEditor() {
  requestAnimationFrame(() => document.getElementById("workspace-composer-input")?.focus());
}
