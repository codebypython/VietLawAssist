import { lazy, Suspense, useState } from "react";
import { Search } from "lucide-react";
import { apiClient } from "@/api/client";
import { courseUrl } from "@/context/evidence";
import type { BookCitation } from "@/context/textbook";
import type { Unit } from "@/api/types";
import LegalMarkdownRenderer from "@/components/LegalMarkdownRenderer";
import { formatChapterSelectLabel } from "@/lib/displayLabels";
import { ThemedDropdown } from "@/components/ui/ThemedDropdown";
import { useResource } from "./useResource";
const BookReader = lazy(() => import("./BookReader"));
const OpenReader = lazy(() => import("./OpenReader"));
function stripDuplicateHeading(content: string, title?: string): string {
  if (!title) return content;
  const norm = (s: string) => s.replace(/^#+\s*/, "").replace(/[^\p{L}\p{N}]+/gu, " ").trim().toLowerCase();
  const target = norm(title);
  if (!target) return content;
  const lines = content.split(/\r?\n/);
  if (lines.length > 0 && norm(lines[0]) === target) {
    return lines.slice(1).join("\n").replace(/^\s+/, "");
  }
  return content;
}

export default function CurriculumHub({
  ask,
  user,
  ...reader
}: {
  ask: (q: string) => void;
  user?: string;
  active: boolean;
  source?: BookCitation;
  returnToAnswer: () => void;
}) {
  const [q, search] = useState("");
  const [text, set] = useState("");
  const [index, select] = useState(0);
  const [chapterMenuOpen, setChapterMenuOpen] = useState(false);
  const [unit, pick] = useState<Unit>();
  const { data, status } = useResource(apiClient.getCurriculumChapters);
  const matched = useResource(
    () => (q ? apiClient.searchCurriculum(q, 20) : Promise.resolve({ results: [] })),
    q,
  );
  if (data?.textbook298) {
    return (
      <div className="library">
        <Suspense fallback={<p role="status">Đang mở mục lục…</p>}>
          <BookReader
            {...reader}
            user={user}
            catalog={data.textbook298}
            chapters={data.chapters}
            ask={ask}
          />
        </Suspense>
      </div>
    );
  }
  const chapter = data?.chapters[index];
  const items = q
    ? (matched.data?.results ?? [])
    : chapter
      ? [...chapter.theory_units, ...chapter.barem_sections]
      : [];
  const selected = unit ?? items[0];
  const heading = selected?.chapter_title ?? chapter?.chapter_title;
  return (
    <div className="library">
      <h1>Giáo trình</h1>
      {reader.source && (
        <div className="callout" role="status">
          {data && "Ấn bản này chưa được bật trong thư viện. "}
          <button className="quiet" onClick={reader.returnToAnswer}>
            Trở về lời giải
          </button>
        </div>
      )}
      <p className="lead">Đọc theo chương hoặc ôn lại một khái niệm.</p>
      {data?.chapters.length === 0 ? (
        <Suspense fallback={<p role="status">Đang mở tập ôn…</p>}>
          <OpenReader ask={ask} />
        </Suspense>
      ) : (
        <form
          className="filters"
          onSubmit={(e) => {
            e.preventDefault();
            search(text.trim());
            pick(undefined);
          }}
        >
          <input
            className="field"
            aria-label="Tìm giáo trình"
            placeholder="Tìm trong giáo trình…"
            value={text}
            onChange={(e) => set(e.target.value)}
          />
          <button className="primary">
            <Search />
            Tìm
          </button>
          <ThemedDropdown
            open={chapterMenuOpen}
            onOpenChange={setChapterMenuOpen}
            openUp={false}
            triggerAriaLabel="Chọn chương"
            triggerLabel={
              q
                ? "Kết quả tìm kiếm"
                : chapter
                  ? formatChapterSelectLabel(chapter.chapter_number, chapter.chapter_title)
                  : "Chọn chương"
            }
            minWidth={260}
            maxWidth={420}
            triggerMaxWidth={420}
          >
            <div className="vl-dropdown-header">Chương giáo trình</div>
            {data?.chapters.map((ch, i) => (
              <button
                key={ch.chapter_number}
                type="button"
                className={`vl-dropdown-item${!q && index === i ? " is-active" : ""}`}
                onClick={() => {
                  select(i);
                  pick(undefined);
                  search("");
                  set("");
                  setChapterMenuOpen(false);
                }}
              >
                <span className="vl-dropdown-item-main">
                  {formatChapterSelectLabel(ch.chapter_number, ch.chapter_title)}
                </span>
              </button>
            ))}
          </ThemedDropdown>
          {q && (
            <button
              className="quiet"
              type="button"
              onClick={() => {
                pick(undefined);
                search("");
                set("");
              }}
            >
              Xem theo chương
            </button>
          )}
        </form>
      )}
      {q ? matched.status : status}
      {data?.chapters.length !== 0 &&
        !(q ? matched.status : status) &&
        (!selected ? (
          <p>Không có nội dung phù hợp. Thử từ khóa khác.</p>
        ) : (
          <div className="chapters">
            <div className="units" aria-label="Các mục trong chương">
              {items.map((u) => (
                <button
                  key={u.chunk_id}
                  aria-current={u === selected ? "true" : undefined}
                  onClick={() => pick(u)}
                >
                  {u.section_title}
                </button>
              ))}
            </div>
            <article key={selected.chunk_id}>
              <div className="eyebrow">{heading}</div>
              <h2>{selected.section_title}</h2>
              {courseUrl(selected) && (
                <p className="sub">
                  {[selected.author, selected.edition, selected.license]
                    .filter(Boolean)
                    .join(" · ")}{" "}
                  <a
                    className="inline-source"
                    href={courseUrl(selected)}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    Trang {selected.page} ↗
                  </a>
                </p>
              )}
              <LegalMarkdownRenderer content={stripDuplicateHeading(selected.content, selected.section_title)} />
              <button
                className="soft mt-5"
                onClick={() =>
                  ask(
                    "Dựa trên mục “" +
                      selected.section_title +
                      "” (" +
                      heading +
                      "), hãy giải thích và cho ví dụ.\n\n" +
                      selected.content,
                  )
                }
              >
                Hỏi về mục này
              </button>
            </article>
          </div>
        ))}
    </div>
  );
}
