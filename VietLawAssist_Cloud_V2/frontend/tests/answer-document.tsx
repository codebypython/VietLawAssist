import React from "react";
import { createRoot } from "react-dom/client";
import LegalMarkdownRenderer from "@/components/LegalMarkdownRenderer";
import { AnswerActions } from "@/components/AnswerActions";
import "../src/index.css";
import "../src/study.css";

const markdown = [
  "## Phân tích thừa kế",
  "",
  "Căn cứ **Điều 651** và ~~bỏ nội dung cũ~~. [1](#can-cu-1) [2](#can-cu-1-lan-2)",
  "",
  "1. Xác định **di sản**",
  "   - Xem *phần hưởng*",
  "2. Xác định người thừa kế",
  "",
  "| Họ tên | Ghi chú | Điều luật | Tỷ lệ | Thực nhận |",
  "| :--- | --- | --- | ---: | ---: |",
  "| Nguyễn Thị Ánh | A \\| B | 651 | ½ | 270.000.000 đồng |",
  "",
  "1. | Người | Phần nhận |",
  "   | --- | ---: |",
  "   | Lê An | 135.000.000 đồng |",
  "2. Đối chiếu tổng số",
  "",
  "> Lưu ý về căn cứ",
  "",
  "Công thức $\\frac{2}{3}$ và \\(x^2\\).",
  "",
  "> 16 tuổi",
  "",
  "[Văn bản pháp luật](https://vbpl.vn/TW/Pages/vbpq-toanvan.aspx?ItemID=95942)",
  "",
  "[Ảnh ngoài](/test-image) ![Mô tả ảnh](/test-image)",
  "",
  '<img src="/test-image"><script>alert("test")</script>',
].join("\n");

createRoot(document.getElementById("root")!).render(
  <>
    <div id="loi-giai" className="answer-body">
      <aside className="callout" role="status">Câu trả lời có thể chưa chính xác</aside>
      <LegalMarkdownRenderer
        content={markdown}
        onCitationClick={(href) => {
          if (href !== "#can-cu-1") return false;
          document.getElementById("can-cu-1")?.focus();
          return true;
        }}
      />
      <section>
        <span id="can-cu-1-lan-2" className="sr-only" data-export-anchor />
        <h3 id="can-cu-1" tabIndex={-1}>Căn cứ Điều 651</h3>
        <p>Bộ luật Dân sự</p>
        <button type="button">Không xuất nút</button>
        <div data-no-export>Không xuất tùy chọn</div>
      </section>
    </div>
    <AnswerActions rootId="loi-giai" title="Lời giải thừa kế" />
  </>,
);
