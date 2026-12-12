import { useState } from "react";
import { ArrowLeft, ArrowRight, ChevronRight, Search } from "lucide-react";
import { apiClient } from "@/api/client";
import type { OpenSource } from "./reasoning/CitationPanel";
import { useResource } from "./useResource";

export default function CorpusExplorer({
  open,
  ask,
}: {
  open: OpenSource;
  ask: (q: string) => void;
}) {
  const [text, set] = useState("");
  const [q, search] = useState("");
  const [lawCode, choose] = useState("");
  const [offset, page] = useState(0);
  const [related, toggle] = useState(false);
  const codes = useResource(apiClient.getCorpusCodes);
  const limit = 12;
  const result = useResource(
    async () => {
      if (related && q) {
        const { results } = await apiClient.searchHybrid({ query: q, topK: 12 });
        return { items: results, total: results.length };
      }
      return apiClient.getCorpusArticles({
        lawCode,
        q: q.replace(/^điều\s+(?=\d+$)/i, ""),
        limit,
        offset,
      });
    },
    JSON.stringify([q, lawCode, offset, related]),
  );
  const data = result.data;
  return (
    <div className="library">
      <h1>Tra cứu luật</h1>
      <p className="lead">Tìm theo số điều hoặc từ khóa. Mở văn bản để xem nội dung và hiệu lực.</p>
      <form
        className="filters"
        onSubmit={(e) => {
          e.preventDefault();
          page(0);
          search(text.trim());
        }}
      >
        <input
          className="field"
          aria-label="Tìm điều luật"
          placeholder="Ví dụ, Điều 644 hoặc thừa kế"
          value={text}
          onChange={(e) => set(e.target.value)}
        />
        <button className="primary">
          <Search />
          Tìm
        </button>
        <select
          className="field"
          disabled={related}
          aria-label="Bộ luật"
          value={lawCode}
          onChange={(e) => {
            choose(e.target.value);
            page(0);
          }}
        >
          <option value="">Tất cả văn bản</option>
          {codes.data?.codes.map((c) => (
            <option key={c.law_code} value={c.law_code}>
              {c.law_name} ({c.article_count})
            </option>
          ))}
        </select>
        <label>
          <input
            type="checkbox"
            checked={related}
            onChange={(e) => {
              toggle(e.target.checked);
              page(0);
              search(text.trim());
              choose("");
            }}
          />{" "}
          Tìm nguồn liên quan
        </label>
      </form>
      {codes.status}
      {result.status}
      {data && (
        <>
          <div className="section-head">
            <h2>{data.total} kết quả</h2>
            {q && (
              <button
                className="quiet"
                onClick={() => {
                  page(0);
                  set("");
                  search("");
                  toggle(false);
                  choose("");
                }}
              >
                Đặt lại
              </button>
            )}
          </div>
          {!data.items.length && <p>Thử từ khóa ngắn hơn hoặc chọn bộ luật khác.</p>}
          {data.items.map((h, i) => {
            const id = h.article_id;
            const article = id && (!related || !q || h.doc_type === "article");
            return article ? (
              <button key={id} className="source-row" onClick={() => open({ articleId: id })}>
                <span className="source-main">
                  <span className="sub">
                    {h.law_name || h.law_code} · Điều {h.article_number}
                  </span>
                  <strong>{h.title}</strong>
                  {h.deprecation_warning && (
                    <span className="caution">{String(h.deprecation_warning)}</span>
                  )}
                </span>
                <ChevronRight />
              </button>
            ) : (
              <details key={i}>
                <summary>{h.title}</summary>
                <p className="prose-text">{h.content}</p>
                <button
                  className="soft"
                  onClick={() =>
                    ask("Giải thích nội dung sau và cho ví dụ minh họa.\n" + h.content)
                  }
                >
                  Hỏi về đoạn này
                </button>
              </details>
            );
          })}
          {data.total > limit && (
            <div className="actions pagination">
              <button className="soft" disabled={!offset} onClick={() => page(offset - limit)}>
                <ArrowLeft />
                Trước
              </button>
              <span>
                {offset + 1} – {offset + data.items.length}
              </span>
              <button
                className="soft"
                disabled={offset + limit >= data.total}
                onClick={() => page(offset + limit)}
              >
                Sau
                <ArrowRight />
              </button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
