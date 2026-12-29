import { useState } from "react";
import { parseLookup, lookupRows, locationLabel } from "@/context/article-lookup";
import { ArrowLeft, ArrowRight, ChevronRight, Search } from "lucide-react";
import { apiClient } from "@/api/client";
import { classifyCorpusLaw, formatLawOptionLabel } from "@/lib/displayLabels";
import { ThemedDropdown } from "@/components/ui/ThemedDropdown";
import type { ArticleList, Hit, StatuteArticle } from "@/api/types";
import { dateClarification, legalUpdate, sharedLegalUpdate } from "@/context/legal-update";
import type { OpenSource } from "./reasoning/CitationPanel";
import { useResource } from "./useResource";

type CorpusResults = Omit<ArticleList, "items"> & {
  items: (Hit | StatuteArticle)[];
  dateMessage?: string;
  searchMode?: "fts_fast" | "neural_hybrid";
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
  const [lawMenuOpen, setLawMenuOpen] = useState(false);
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
          searchMode: data.search_mode,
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
        <ThemedDropdown
          open={lawMenuOpen && !related}
          onOpenChange={(next) => !related && setLawMenuOpen(next)}
          openUp={false}
          align="right"
          triggerAriaLabel="Bộ luật"
          triggerTitle={
            lawCode
              ? codes.data?.codes.find((c) => c.law_code === lawCode)?.law_name || lawCode
              : "Tất cả văn bản"
          }
          triggerLabel={
            lawCode
              ? (() => {
                  const found = codes.data?.codes.find((c) => c.law_code === lawCode);
                  return found ? formatLawOptionLabel(found.law_name, found.article_count) : lawCode;
                })()
              : "Tất cả văn bản"
          }
          minWidth={280}
          maxWidth={380}
        >
          <div className="vl-dropdown-header">Chọn bộ luật</div>
          <button
            type="button"
            className={`vl-dropdown-item${!lawCode ? " is-active" : ""}`}
            onClick={() => {
              choose("");
              page(0);
              setLawMenuOpen(false);
            }}
          >
            <span className="vl-dropdown-item-main">Tất cả văn bản</span>
          </button>
          {(() => {
            const allCodes = codes.data?.codes ?? [];
            const groups: Array<{
              tier: "core" | "supplement" | "historical";
              title: string;
              items: Array<typeof allCodes[number] & { countLabel: string }>;
            }> = [
              { tier: "core", title: "Văn bản trọng tâm môn PLĐC", items: [] },
              { tier: "supplement", title: "Điều luật trích dẫn bổ trợ đề thi", items: [] },
              { tier: "historical", title: "Văn bản hết hiệu lực (đối chiếu đề cũ)", items: [] },
            ];
            for (const c of allCodes) {
              const info = classifyCorpusLaw(c.law_code, c.law_name, c.article_count);
              const g = groups.find((x) => x.tier === info.tier);
              if (g) g.items.push({ ...c, countLabel: info.countLabel });
            }
            return groups
              .filter((g) => g.items.length > 0)
              .map((g) => (
                <div key={g.tier}>
                  <div className="vl-dropdown-divider" />
                  <div className="vl-dropdown-header">{g.title}</div>
                  {g.items.map((c) => (
                    <button
                      key={c.law_code}
                      type="button"
                      className={`vl-dropdown-item${lawCode === c.law_code ? " is-active" : ""}`}
                      title={`${c.law_name} (${c.countLabel})`}
                      onClick={() => {
                        choose(c.law_code);
                        page(0);
                        setLawMenuOpen(false);
                      }}
                    >
                      <span className="vl-dropdown-item-main">{c.law_name}</span>
                      <span className="vl-dropdown-item-meta">
                        <span className="vl-dropdown-badge">{c.countLabel}</span>
                      </span>
                    </button>
                  ))}
                </div>
              ));
          })()}
        </ThemedDropdown>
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
      <details className="corpus-scope-note mt-2 rounded-lg border border-[var(--line)] bg-[var(--rail)] px-3 py-2 text-xs">
        <summary className="cursor-pointer font-semibold">
          Vì sao kho luật có 913 điều tinh tuyển trên 19 văn bản?
        </summary>
        <ul className="mt-2 list-disc space-y-1 pl-4 opacity-90">
          <li><strong>6 bộ luật cốt lõi</strong> (BLDS 2015, BLHS 2015, Hiến pháp 2013, BLLĐ 2019, Luật HNGĐ 2014, Luật XLVPHC 2012) chiếm <strong>95,4% (871/913 điều)</strong>.</li>
          <li><strong>10 văn bản bổ trợ</strong> trích chọn đúng các điều khoản thường xuất hiện trong đề thi môn Pháp luật Đại cương.</li>
          <li><strong>3 văn bản hết hiệu lực</strong> được giữ lại để cảnh báo đối chiếu khi sinh viên tra cứu hoặc hỏi đề cũ.</li>
          <li>Các câu hỏi ngoài phạm vi kho luật sẽ được <strong>Abstain Gate</strong> từ chối an toàn, đảm bảo <strong>0 bịa điều luật</strong>.</li>
        </ul>
      </details>
      {result.status}
      {data && (
        <>
          <div className="section-head">
            <div className="flex items-center gap-2 flex-wrap">
              <h2>{data.total} kết quả</h2>
              {data.searchMode && (
                <span className="rounded-full border border-[var(--line)] bg-[var(--rail)] px-2.5 py-0.5 text-[11px] font-medium">
                  {data.searchMode === "neural_hybrid" ? "Tìm ngữ nghĩa AI" : "Tìm nhanh FTS5"}
                </span>
              )}
            </div>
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
