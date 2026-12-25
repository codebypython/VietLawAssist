import { useState } from "react";
import { parseLookup, lookupRows, locationLabel } from "@/context/article-lookup";
import { ArrowLeft, ArrowRight, ChevronRight, Search } from "lucide-react";
import { apiClient } from "@/api/client";
import { formatLawOptionLabel } from "@/lib/displayLabels";
import type { ArticleList, Hit, StatuteArticle } from "@/api/types";
import { dateClarification, legalUpdate, sharedLegalUpdate } from "@/context/legal-update";
import type { OpenSource } from "./reasoning/CitationPanel";
import { useResource } from "./useResource";

type CorpusResults = Omit<ArticleList, "items"> & {
  items: (Hit | StatuteArticle)[];
  dateMessage?: string;
};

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
  const exact = !related ? parseLookup(q) : undefined;
  const mismatch = exact?.lawCode && lawCode && exact.lawCode !== lawCode;
  const result = useResource<CorpusResults>(
    async () => {
      if (related && q) {
        const data = await apiClient.searchHybrid({ query: q, topK: 12 });
        return {
          items: data.results,
          total: data.results.length,
          dateMessage: dateClarification(data.abstain),
          ...legalUpdate(data),
        };
      }
      if (exact) {
        const empty = { items: [], total: 0 };
        if (mismatch) return empty;
        try {
          const data = await apiClient.lookupStatute({
            articleNumber: exact.articleNumber,
            lawCode: exact.lawCode || lawCode,
            clause: typeof exact.clause === "string" ? exact.clause : undefined,
            point: typeof exact.clause === "string" ? exact.point : undefined,
          });
          const items = lookupRows(data, exact, lawCode);
          return { items, total: items.length, ...sharedLegalUpdate(items) };
        } catch (e) {
          if ((e as { status?: number }).status === 404) return empty;
          throw e;
        }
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
  const updateNotice = data && legalUpdate(data).legal_update_notice;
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
          placeholder="Nhập số điều, khoản, tên văn bản luật hoặc từ khóa cần tra cứu…"
          value={text}
          onChange={(e) => set(e.target.value)}
        />
        <button className="primary">
          <Search />
          Tìm
        </button>
        <select
          className="field max-w-xs"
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
            <option key={c.law_code} value={c.law_code} title={`${c.law_name} (${c.article_count})`}>
              {formatLawOptionLabel(c.law_name, c.article_count)}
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
          {updateNotice && <p className="sub">{updateNotice}</p>}
          {!data.items.length && data.dateMessage && <p role="status">{data.dateMessage}</p>}
          {!data.items.length && !data.dateMessage && (
            <p>
              {mismatch
                ? "Văn bản trong ô tìm kiếm khác với bộ luật đang chọn. Chọn Tất cả văn bản để tìm theo đề."
                : exact
                  ? "Chưa tìm thấy điều này trong phạm vi tra cứu. Hãy kiểm tra bộ luật và số điều."
                  : "Thử từ khóa ngắn hơn hoặc chọn bộ luật khác."}
            </p>
          )}
          {exact && data.items.length > 1 && (
            <p className="sub">Nhiều văn bản có cùng số điều. Chọn văn bản cần xem.</p>
          )}
          {data.items.map((h, i) => {
            const id = h.article_id;
            const article = id && (!related || !q || h.doc_type === "article");
            return article ? (
              <button
                key={id}
                className="source-row"
                onClick={() =>
                  open({
                    articleId: id,
                    asOf: h.as_of,
                    ...(typeof exact?.clause === "string" && {
                      snapshot: { ...h, content: h.content || ("full_text" in h ? h.full_text : undefined),
                        doc_id: id, doc_type: "article" },
                    }),
                    clauses: exact?.clause ? [exact.clause] : [],
                    point: exact?.point,
                    context: exact && locationLabel(exact),
                    articleNumber: exact?.articleNumber,
                    lawCode: exact ? h.law_code : undefined,
                  })
                }
              >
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
