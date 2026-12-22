import { useState, useEffect } from "react";
import { BookOpen, ExternalLink } from "lucide-react";
import sections from "../open-sections.json";

export default function OpenReader({ ask }: { ask: (query: string) => void }) {
  const [index, select] = useState(0);
  const [page, setPage] = useState("");
  const n = sections[index];
  useEffect(() => {
    let keep = true;
    let url = "";
    // Only load the booklet when requested. The pilot serves authenticated JS chunks.
    import("../VietLaw-on-tap.pdf?inline")
      .then(async ({ default: encoded }) => {
        if (!keep) return;
        const bytes = encoded.startsWith("data:")
          ? Uint8Array.from(atob(encoded.slice(encoded.indexOf(",") + 1)), (c) => c.charCodeAt(0))
          : await (await fetch(encoded, { mode: "same-origin" })).arrayBuffer();
        if (!keep) return;
        url = URL.createObjectURL(new Blob([bytes], { type: "application/pdf" }));
        setPage(url);
      })
      .catch(() => setPage(""));
    return () => {
      keep = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, []);
  return (
    <section className="open-reader">
      <h2>Đọc thêm · Sáu chủ đề nền tảng</h2>
      <p className="sub">
        Chưa có giáo trình chính thức được đối chiếu. Tập ôn của VietLaw có phân trang riêng. Các
        mục VOER được dẫn theo tiêu đề vì bản trực tuyến không phân trang.
      </p>
      <div className="chapters">
        <div className="units">
          {sections.map((item, i) => (
            <button
              key={item.page}
              aria-current={index === i ? "true" : undefined}
              onClick={() => select(i)}
            >
              {item.title}
            </button>
          ))}
        </div>
        <article key={n.page}>
          <div className="eyebrow">
            {n.group} · Trang {n.page} / 6
          </div>
          <h2>{n.title}</h2>
          <p className="lead">{n.lead}</p>
          {n.sections.map(([name, text]) => (
            <section key={name}>
              <h3>{name}</h3>
              <p>{text}</p>
            </section>
          ))}
          <aside className="callout">
            <h3>Tự kiểm tra</h3>
            <p>{n.question}</p>
            <details>
              <summary>Gợi ý</summary>
              <p>{n.hint}</p>
            </details>
          </aside>
          <div className="actions">
            {page && (
              <a
                className="soft read-page"
                target="_blank"
                rel="noopener noreferrer"
                href={page + "#page=" + n.page}
              >
                <BookOpen size={16} />
                Mở trang {n.page} tập ôn
              </a>
            )}
            <button
              className="quiet"
              onClick={() =>
                ask(
                  n.question +
                    "\n\nHãy giải thích theo lý thuyết về " +
                    n.heading.toLocaleLowerCase("vi") +
                    ".",
                )
              }
            >
              Hỏi về mục này
            </button>
          </div>
          <footer className="sub">
            <a
              className="inline-source"
              href={n.url + "#:~:text=" + encodeURIComponent(n.heading)}
              target="_blank"
              rel="noopener noreferrer"
            >
              {n.heading} · VOER <ExternalLink size={13} className="inline" />
            </a>
            <p>
              {n.module} · Cập nhật {n.date} ·{" "}
              <a
                className="underline"
                target="_blank"
                rel="noopener noreferrer"
                href="https://voer.edu.vn/profile/435"
              >
                Hồ sơ 435
              </a>{" "}
              chưa hiện tên tác giả ·{" "}
              <a
                className="underline"
                target="_blank"
                rel="noopener noreferrer"
                href="https://creativecommons.org/licenses/by/3.0/"
              >
                CC BY 3.0
              </a>
            </p>
            <p>
              VietLaw biên soạn lại lý thuyết và thêm bài tập. Ví dụ trong nguồn có thể viện dẫn
              luật cũ. Hãy tra cứu văn bản chính thức trước khi áp dụng.
            </p>
          </footer>
        </article>
      </div>
    </section>
  );
}
