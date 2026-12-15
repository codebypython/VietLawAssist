import { byline, cleanSection, locator, reviewLabel } from "@/context/textbook";
import LegalMarkdownRenderer from "@/components/LegalMarkdownRenderer";
import { BookOpen, ChevronRight, Landmark } from "lucide-react";
import type { Citation, Provenance, StatuteRequest } from "@/api/types";
import {
  checkedArticle,
  needsDateReview,
  sourceReviewDay,
  courseUrl,
  lawHit,
  articleUrl,
  sourceId,
  studySection,
  type Evidence,
  type Reference,
} from "@/context/evidence";

export type OpenSource = (req: StatuteRequest) => void;

export function showCitation(e: Evidence, link: Reference, open: OpenSource, asOf?: string) {
  const hit = e.sources[link.index];
  if (hit.book) {
    open({ book: hit.book, fixture: hit.fixture, context: link.text, returnHref: link.href });
    return;
  }
  if (studySection(hit)) {
    open({ studyNote: hit, context: link.text, returnHref: link.href });
    return;
  }
  open({
    articleId: sourceId(hit),
    snapshot: hit,
    conflictingVersions: e.conflicts[link.index],
    quote: link.quote,
    clauses: link.clause ? [link.clause] : [],
    point: link.point,
    context: link.text,
    asOf: hit.as_of ?? asOf,
  });
}
function returnTo(link: Reference) {
  const el = document.querySelector<HTMLElement>('.answer-body a[href="' + link.href + '"]');
  el?.focus({ preventScroll: true });
  el?.scrollIntoView({ block: "center" });
}

export function CitationPanel({
  p,
  open,
  clauses = [],
  evidence,
}: {
  p?: Provenance;
  open: OpenSource;
  clauses?: Citation[];
  evidence: Evidence;
}) {
  const { sources, links } = evidence;
  const mentionsBySource = new Map<number, Reference[]>();
  for (const link of links) {
    const existing = mentionsBySource.get(link.index);
    if (existing) existing.push(link);
    else mentionsBySource.set(link.index, [link]);
  }
  const verified = p?.verified_parts?.source_ids ?? [];
  if (!sources.length && !verified.length)
    return <p className="sub">Chưa có văn bản đi kèm lời đáp.</p>;
  return (
    <section className="sources">
      <h3 tabIndex={-1}>Nguồn và căn cứ</h3>
      {sources.map((h, i) => {
        const id = sourceId(h);
        const study = studySection(h);
        const article = lawHit(h) && id;
        const checked = article
          ? checkedArticle(h, p)
          : !!id && !!h.content?.trim() && p?.verified_parts?.textbook_ids?.includes(id);
        const mentions = mentionsBySource.get(i) ?? [];
        if (h.book && mentions.length) {
          const u = h.book;
          const name =
            (h.fixture ? "Học liệu mô phỏng" : "Giáo trình 2023") +
            " · Chương " +
            u.chapter_number +
            " · " +
            cleanSection(u) +
            (h.fixture ? "" : " · " + byline);
          return (
            <div className="reference book-reference" key={i}>
              {mentions.map((link) => (
                <span
                  key={link.href}
                  className="sr-only"
                  data-export-anchor
                  id={link.href.slice(1)}
                />
              ))}
              <button
                className="source-row"
                data-export-citation={
                  i + 1 + ". " + name + " · " + locator(u) + " · Trang chưa xác minh"
                }
                onClick={() => showCitation(evidence, mentions[0], open)}
              >
                <span className="source-icon">
                  <BookOpen />
                </span>
                <span className="source-main">
                  <strong>
                    {i + 1}. {name}
                  </strong>
                  <span>{locator(u)}</span>
                  <span className="sub">{reviewLabel(u)} · Trang chưa xác minh</span>
                </span>
                <ChevronRight />
              </button>
              <div className="backrefs" data-no-export>
                {mentions.map((link, j) => (
                  <button key={link.href} onClick={() => returnTo(link)}>
                    ↩ Về nhận định {j + 1}
                  </button>
                ))}
              </div>
            </div>
          );
        }
        const numbers = [
          ...new Set(
            clauses
              .filter((c) => c.article_id === id && c.clause_number != null)
              .map((c) => c.clause_number!),
          ),
        ];
        const name = [
          study && "Học liệu F-LEARNING · Mục " + study,
          h.law_name || h.law_code,
          h.article_number && "Điều " + h.article_number,
          p?.exam && h.as_of && "Đối chiếu ngày " + h.as_of.split("-").reverse().join("/"),
          checked && numbers.length ? "Khoản " + numbers.join(", ") : "",
          (h.title && h.article_number
            ? h.title.replace(new RegExp("^Điều\\s+" + h.article_number + "\\s*[.:]\\s*", "i"), "")
            : h.title) ||
            h.chapter ||
            (!article ? "Học liệu" : "Văn bản"),
        ]
          .filter(Boolean)
          .join(" · ");
        const note = checked
          ? article
            ? "Trích dẫn đã đối soát ở cấp điều luật"
            : "Đã đối chiếu học liệu"
          : article && verified.includes(article)
            ? "Đã khớp số điều, cần kiểm tra văn bản chính thức và hiệu lực"
            : "Tài liệu tham khảo";
        const href = article ? articleUrl(h) : courseUrl(h);
        const content = (
          <>
            <span className="source-icon">{article ? <Landmark /> : <BookOpen />}</span>
            <span className="source-main">
              <strong>
                {i + 1}. {name}
              </strong>
              <span className={checked ? "good" : "sub"}>{note}</span>
              {h.deprecation_warning && <span className="caution">{h.deprecation_warning}</span>}
              {h.applicability_note && <span className="caution">{h.applicability_note}</span>}
            </span>
          </>
        );
        return (
          <div className="reference" key={i}>
            {mentions.map((link) => (
              <span
                key={link.href}
                className="sr-only"
                data-export-anchor
                id={link.href.slice(1)}
              />
            ))}
            {study ? (
              <button
                className="source-row"
                data-export-citation={i + 1 + ". " + name + " · " + note}
                onClick={() => mentions.length
                  ? showCitation(evidence, mentions[0], open)
                  : open({ studyNote: h })}
              >
                {content}
                <ChevronRight />
              </button>
            ) : article ? (
              <button
                className="source-row"
                data-export-citation={i + 1 + ". " + name + " · " + note}
                data-export-href={href}
                onClick={() =>
                  open({
                    articleId: article,
                    snapshot: h,
                    conflictingVersions: evidence.conflicts[i],
                    clauses: checked ? numbers : [],
                    asOf: sourceReviewDay(h, p),
                  })
                }
              >
                {content}
                <ChevronRight />
              </button>
            ) : (
              <details>
                <summary>{content}</summary>
                <p className="prose-text">{h.content || "Chưa có trích đoạn."}</p>
                <p className="sub">
                  {[h.author, h.edition, h.license].filter(Boolean).join(" · ")}
                </p>
              </details>
            )}
            {p?.claim_links
              ?.filter((l) => l.source_id === id)
              .map((l, j) => (
                <blockquote className="quote" key={j}>
                  <LegalMarkdownRenderer content={l.claim} />
                  <p>{l.quote}</p>
                </blockquote>
              ))}
            {article && (h.source_doc || h.document_number || h.effective_date) && (
              <p className="sub">
                {[
                  h.document_number || h.source_doc,
                  h.effective_date && "Hiệu lực từ " + h.effective_date,
                  h.as_of_status === "active_in_snapshot" &&
                  !evidence.conflicts[i] &&
                  !needsDateReview(h, sourceReviewDay(h, p))
                    ? "Còn hiệu lực theo kho tại ngày đối chiếu"
                    : h.as_of_status
                      ? "Cần kiểm tra hiệu lực"
                      : "",
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
            )}
            {href && (
              <a href={href} className="inline-source" rel="noopener noreferrer" target="_blank">
                {article ? "Mở văn bản chính thức" : "Xem trang " + h.page}
              </a>
            )}
            {mentions.length > 0 && (
              <div data-no-export className="backrefs">
                {mentions.map((link, j) => (
                  <button
                    type="button"
                    key={link.href}
                    onClick={() => returnTo(link)}
                    title={link.text}
                  >
                    ↩ Về nhận định {j + 1}
                  </button>
                ))}
              </div>
            )}
          </div>
        );
      })}
      {verified
        .filter((id) => !sources.some((h) => sourceId(h) === id))
        .map((id) => (
          <p className="sub" key={id}>
            Thiếu thông tin để mở văn bản. <span title="Mã nguồn">{id}</span>
          </p>
        ))}
    </section>
  );
}
