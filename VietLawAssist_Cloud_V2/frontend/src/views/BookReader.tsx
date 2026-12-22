import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { ArrowLeft, ArrowRight, BookOpen, Bookmark, FileText, Search } from "lucide-react";
import { apiClient } from "@/api/client";
import type { Chapter } from "@/api/types";
import { readerStorageNotice } from "@/context/retention";
import { useBook } from "@/context/LocalBook";
import {
  byline,
  sameBook,
  type BookCitation,
  cleanSection,
  isBook,
  locator,
  pdfDigest,
  reviewLabel,
  unitMeta,
  type Catalog,
  type BookUnit,
} from "@/context/textbook";
import {
  findStudy,
  sectionForPage,
  reviseProgress,
  type StudyEdit,
  localBookKey,
  readProgress,
  readerWindow,
  type Learning,
  type Progress,
  type Section,
} from "@/context/study";
import { useResource } from "./useResource";
import { useWorkspaceSessions } from "@/context/WorkspaceSessionContext";
import { AccountReader, type SavedReader } from "./AccountReader";
import "./book-reader.css";
import guide from "./learning.json";

const OriginalBook = lazy(() => import("./OriginalBook"));
const learning = guide as unknown as Learning;
type Entry = { chapter: number; label: string; section?: Section; unit?: BookUnit; key: string };
const title = (e: Entry) => e.section?.title || (e.unit && cleanSection(e.unit)) || e.label;
const startOf = (e: Entry) => e.unit?.spans[0].pdf ?? e.section?.start_pdf ?? 1;
const size = 8;

const lessonIds = new Set(learning.chapters.flatMap(c=>c.sections.map(s=>s.id)));

type ReaderProps = {
  active: boolean;
  source?: BookCitation;
  returnToAnswer: () => void;
  catalog: Catalog;
  chapters: Chapter[];
  ask: (s: string) => void;
  user?: string;
};

export default function BookReader(props: ReaderProps) {
  const {features, profile} = useWorkspaceSessions();
  if (features.reader_sync === true && profile?.role === "student" && props.user &&
      props.catalog.source_sha256 === pdfDigest && props.catalog.mode !== "fixture") {
    return (
      <AccountReader user={props.user} edition={pdfDigest} ids={lessonIds}>
        {reader => <Reader {...props} reader={reader} />}
      </AccountReader>
    );
  }
  return <Reader {...props} />;
}

function Reader({catalog, chapters, ask, user, active, source, returnToAnswer, reader}:
  ReaderProps & {reader?: SavedReader}) {
  const fixture = catalog.mode === "fixture";
  const { profile } = useWorkspaceSessions();
  const { remember } = useBook();
  useEffect(() => {
    remember(catalog);
  }, [catalog, remember]);
  const storeKey = user && !reader ? localBookKey(user, catalog.source_sha256) : undefined;
  const [localMemory, save] = useState<Progress>(() => {
    try {
      return readProgress(storeKey ? localStorage.getItem(storeKey) : null);
    } catch {
      return readProgress(null);
    }
  });
  const memory = reader?.queue.value ?? localMemory;
  const [unavailable, setUnavailable] = useState(false);
  function update(edit: StudyEdit) {
    if (reader) {
      reader.change(reviseProgress(reader.queue.value, edit));
      return;
    }
    let current = memory;
    if (storeKey && !unavailable) {
      try {
        current = readProgress(localStorage.getItem(storeKey));
      } catch {
        /* Keep unsaved edits in this tab. */
      }
    }
    const next = reviseProgress(current, edit);
    save(next);
    try {
      if (storeKey) localStorage.setItem(storeKey, JSON.stringify(next));
      setUnavailable(!storeKey);
    } catch {
      setUnavailable(true);
    }
  }
  useEffect(() => {
    function sync(e: StorageEvent) {
      if (storeKey && e.key === storeKey && !unavailable) {
        const { notes, marks } = readProgress(e.newValue);
        save((old) => ({ ...old, notes, marks }));
      }
    }
    addEventListener("storage", sync);
    return () => removeEventListener("storage", sync);
  }, [storeKey, unavailable]);
  useEffect(() => {
    if (!active && reader?.queue.dirty) reader.flush();
  }, [active]);
  const groups = useMemo(() => {
    return chapters.map((ch, i) => {
      const units = ch.theory_units
        .map((r) => unitMeta(r, catalog))
        .filter((x): x is BookUnit => !!x);
      const label = ch.chapter_title,
        chapter = i + 1;
      const source = fixture ? undefined : learning.chapters.find((c) => c.number === chapter);
      const sections = source?.sections ?? [];
      const entries: Entry[] = sections.length
        ? sections.map((section) => ({
            section,
            label,
            chapter,
            key: section.id,
            unit:
              units.find(
                (u) => u.section === section.id && u.spans.some((s) => s.pdf === section.start_pdf),
              ) ?? units.find((u) => u.section === section.id),
          }))
        : units.map((unit) => ({ unit, chapter, label, key: unit.doc_id }));
      return { entries, label, overview: source?.overview, units };
    });
  }, [catalog, chapters]);
  const all = useMemo(() => groups.flatMap((g) => g.entries), [groups]);
  const previous = all.find((e) => e.key === memory.id);
  const [chapter, pickChapter] = useState((previous?.chapter ?? 1) - 1);
  const [original, view] = useState(false);
  const [text, type] = useState("");
  const [query, search] = useState("");
  const [saved, filter] = useState(false);
  const [focused, focus] = useState("");
  const [alternate, setAlternate] = useState<BookUnit>();
  const [editing, editNote] = useState("");
  const matched = useResource(
    (signal) =>
      query
        ? apiClient.searchCurriculum(query, 20, true, signal)
        : Promise.resolve({ results: [] }),
    query,
  );
  // Editing a note must not re-run full-text search on every keystroke.
  const savedEntries = useMemo(
    () =>
      saved
        ? all.filter(
            (e) => e.key === editing || memory.marks.includes(e.key) || memory.notes[e.key]?.trim(),
          )
        : undefined,
    [saved, all, editing, memory.marks, memory.notes],
  );
  const entries = useMemo(() => {
    if (savedEntries) return savedEntries;
    if (!query) return groups[chapter]?.entries ?? [];
    const units =
      matched.data?.results.map((r) => unitMeta(r, catalog)).filter((x): x is BookUnit => !!x) ??
      [];
    const hits: Entry[] = units
      .filter((u, i) => !u.section || units.findIndex((v) => v.section === u.section) === i)
      .map((u) => ({
        chapter: u.chapter_number,
        key: u.section || u.doc_id,
        label: u.chapter_title,
        unit: u,
        section: u.section ? all.find((e) => e.key === u.section)?.section : undefined,
      }));
    const seen = new Set(hits.map((e) => e.key));
    const direct = all.filter(
      (e) =>
        !seen.has(e.key) &&
        findStudy(
          [
            title(e),
            e.key,
            e.label,
            e.section?.study,
            e.section?.example,
            e.section?.toc_number,
            e.section?.id === String(e.chapter) ? groups[e.chapter - 1]?.overview : "",
          ].join(" "),
          query,
        ),
    );
    const primary = (e: Entry) =>
      findStudy([title(e), e.key, e.section?.study, e.section?.example].join(" "), query);
    const combined = [...hits, ...direct];
    const exact = combined.find(e => e.key === query);
    if (exact) return [exact, ...combined.filter(e => e !== exact)];
    // Full phrase in a lesson beats partial matches from the page index.
    if (query.trim().split(/\s+/).length >= 5 || /^\d+(?:\.\d+)+$/.test(query))
      return [...combined.filter(primary), ...combined.filter((e) => !primary(e))];
    return combined;
  }, [query, savedEntries, chapter, groups, all, matched.data, catalog]);
  const { selected, start } = readerWindow(entries, focused, query ? "" : memory.id, size);
  const alternatives = useMemo(
    () =>
      query && selected?.section
        ? (matched.data?.results ?? [])
            .map((row) => unitMeta(row, catalog))
            .filter((u): u is BookUnit => !!u && u.section === selected.key)
        : [],
    [query, selected, matched.data, catalog],
  );
  // Only the exact, checked citation carries the rectangle for that claim.
  // A section or even the same chunk may cover several different pages.
  const cited =
    source && source === alternate && source.section === selected?.key && sameBook(source, catalog)
      ? source
      : undefined;
  const unit = cited ?? alternatives.find((u) => u.doc_id === alternate?.doc_id) ?? selected?.unit;
  const section = selected?.section;
  const position = selected ? all.findIndex((e) => e.key === selected.key) : -1;
  const marked = selected && memory.marks.includes(selected.key);
  const [manual, setManual] = useState<{ key: string; pdf: number }>();
  const readingPage =
    manual && manual.key === selected?.key
      ? manual.pdf
      : selected && !query && memory.id === selected.key
        ? memory.pdf
        : selected
          ? startOf(selected)
          : 1;
  // The PDF can be open on a cover or an appendix outside the selected
  // lesson. Only resume there in the PDF, never in a lesson link or note.
  const page =
    original || !selected || !section ||
    (section.start_pdf <= readingPage && readingPage <= section.end_pdf) ||
    unit?.spans.some((s) => s.pdf === readingPage)
      ? readingPage
      : startOf(selected);
  const unmapped = original && !fixture && !sectionForPage(all, page);
  const shown =
    unit && unit.spans.some((s) => s.pdf === page)
      ? unit
      : groups[(selected?.chapter ?? 1) - 1]?.units.find(
          (u) => u.section === section?.id && u.spans.some((s) => s.pdf === page),
        );
  useEffect(() => {
    if (!source || !sameBook(source, catalog)) return;
    const item = all.find((e) => e.key === source.section && e.chapter === source.chapter_number);
    if (!item) return;
    select(item.chapter - 1, item, source.spans[0].pdf);
    setAlternate(source);
    view(false);
    requestAnimationFrame(() => document.querySelector<HTMLElement>(".book-card h2")?.focus());
  }, [source, all, catalog]);
  useEffect(() => {
    if (!active) return;
    const row = document.querySelector<HTMLElement>(".book-list button[aria-current=true]");
    if (row?.parentElement)
      row.parentElement.scrollTop = row.offsetTop - row.parentElement.offsetTop;
  }, [active, selected, start]);

  function hold(entry: Entry, pdf: number) {
    focus(entry.key);
    setManual({ key: entry.key, pdf });
  }
  function showCard() {
    requestAnimationFrame(() => {
      const el = document.querySelector<HTMLElement>(".book-card");
      if (
        el &&
        (el.getBoundingClientRect().top < 90 || el.getBoundingClientRect().top > innerHeight * 0.48)
      )
        el.scrollIntoView({ block: "start" });
    });
  }
  function choose(e: Entry, pdf = startOf(e)) {
    setAlternate(undefined);
    hold(e, pdf);
    update({ id: e.key, pdf });
  }
  function turn(pdf: number) {
    if (!selected || pdf === page) return;
    const entry = sectionForPage(
      all,
      pdf,
      unit?.spans.some((s) => s.pdf === pdf) ? selected : undefined,
    );
    if (entry && entry.key !== selected.key) {
      select(entry.chapter - 1, entry, pdf);
      return;
    }
    hold(selected, pdf);
    update({ id: entry?.key ?? selected.key, pdf });
  }
  function select(i: number, e = groups[i].entries[0], pdf?: number) {
    search("");
    type("");
    filter(false);
    pickChapter(i);
    if (e) choose(e, pdf);
  }
  function jump(n: number) {
    if (entries[n]) choose(entries[n]);
  }
  if (
    !isBook(catalog) ||
    !chapters.length ||
    (!fixture &&
      (catalog.source_sha256 !== pdfDigest ||
        chapters.length !== 7 ||
        chapters.some((ch, i) => ch.chapter_number !== i + 1)))
  )
    return (
      <p role="alert" className="callout">
        Danh mục chưa khớp phiên bản giáo trình. Hãy tải lại.
      </p>
    );
  function showChapter() {
    const item = all[position] ?? previous;
    if (item) select(item.chapter - 1, item, item === all[position] ? page : memory.pdf);
    else select(chapter);
  }
  function readOriginal() {
    if (selected) {
      hold(selected, page);
      update({ id: selected.key, pdf: page });
    }
    view(true);
  }
  const location = shown;
  const ground = location
    ? locator(location)
    : section
      ? "PDF " +
        section.start_pdf +
        (section.end_pdf > section.start_pdf ? "–" + section.end_pdf : "")
      : "";
  return (
    <div className="book-reader">
      {source && (
        <button className="quiet" onClick={returnToAnswer}>
          <ArrowLeft size={16} />
          Trở về lời giải
        </button>
      )}
      <header className="book-intro">
        <div className="eyebrow">
          <BookOpen size={16} />
          {fixture ? "Học liệu mô phỏng" : "Tủ sách cá nhân · Ấn bản 2023"}
        </div>
        <h1>Giáo trình Pháp luật đại cương</h1>
        {!fixture && <p className="sub">{byline}</p>}
        <div className="book-switch">
          <button aria-pressed={!original} onClick={() => view(false)}>
            <BookOpen size={16} />
            Học liệu điện tử
          </button>
          <button aria-pressed={original} disabled={fixture} onClick={readOriginal}>
            <FileText size={16} />
            Đọc giáo trình nguyên bản
          </button>
        </div>
      </header>
      <form
        className="filters"
        onSubmit={(e) => {
          e.preventDefault();
          if (!text.trim()) {
            if (query || saved) showChapter();
            return;
          }
          setAlternate(undefined);
          search(text.trim());
          filter(false);
          focus("");
          setManual(undefined);
        }}
      >
        <input
          type="search"
          value={text}
          className="field"
          maxLength={512}
          onChange={(e) => type(e.target.value)}
          aria-label="Tìm giáo trình"
          placeholder="Tìm nội dung trong 7 chương…"
        />
        <button className="primary">
          <Search size={16} />
          Tìm
        </button>
        <button
          className="quiet"
          type="button"
          aria-pressed={saved}
          onClick={() => {
            if (saved) return showChapter();
            filter(true);
            focus("");
            type("");
            search("");
            setAlternate(undefined);
            setManual(undefined);
          }}
        >
          <Bookmark size={15} />
          Đã lưu
        </button>
        {(query || saved) && (
          <button
            className="quiet"
            type="button"
            onClick={showChapter}
          >
            Xem theo chương
          </button>
        )}
      </form>
      <nav className="book-chapters" aria-label="Chương giáo trình">
        {groups.map((g, i) => (
          <button
            key={i}
            aria-current={!query && !saved && chapter === i ? "true" : undefined}
            title={g.label}
            aria-label={"Chương " + (i + 1) + " · " + g.label}
            onClick={() => select(i)}
          >
            <span>Chương </span>
            {i + 1}
          </button>
        ))}
      </nav>
      <div className="section-head">
        <h2>
          {query
            ? "Kết quả cho “" + query + "”"
            : saved
              ? "Mục đã đánh dấu hoặc ghi chú"
              : groups[chapter]?.label}
        </h2>
        <span className="sub">
          {entries.length} {query ? "kết quả" : "mục"}
        </span>
      </div>
      {reader?.status}
      {query && matched.status}
      {!selected ? (
        <p className="sub" role="status">
          {saved ? "Chưa có mục đã lưu." : !matched.status ? "Không tìm thấy mục phù hợp." : ""}
        </p>
      ) : (
        <div className={"book-grid" + (original ? " reading-pdf" : "")}>
          <div>
            <div className="book-list" aria-label="Mục lục">
              {entries.slice(start, start + size).map((e) => (
                <button
                  key={e.key}
                  aria-current={!unmapped && selected === e ? "true" : undefined}
                  onClick={() => {
                    choose(e);
                    showCard();
                  }}
                >
                  <span>
                    {e.section?.id && e.section.id !== "preface" && e.section.id + " · "}
                    {title(e)}
                    <small>
                      {e.unit ? locator(e.unit) : "PDF " + startOf(e)}
                      {memory.notes[e.key]?.trim() ? " · Có ghi chú" : ""}
                    </small>
                  </span>
                  {memory.marks.includes(e.key) && <Bookmark size={15} fill="currentColor" />}
                </button>
              ))}
            </div>
            {entries.length > size && (
              <div className="book-pager">
                <button
                  className="quiet"
                  disabled={!start}
                  aria-label="Các mục trước"
                  onClick={() => jump(start - size)}
                >
                  <ArrowLeft size={16} />
                </button>
                <span className="sub">
                  {start + 1}–{Math.min(start + size, entries.length)} / {entries.length}
                </span>
                <button
                  className="quiet"
                  disabled={start + size >= entries.length}
                  aria-label="Các mục sau"
                  onClick={() => jump(start + size)}
                >
                  <ArrowRight size={16} />
                </button>
              </div>
            )}
            <p className="sub book-progress">
              Vị trí đọc ·{" "}
              {original
                ? "PDF " + page + " / 298"
                : position >= 0
                  ? "Mục " + (position + 1) + " / " + all.length
                  : "Kết quả tìm kiếm"}
            </p>
          </div>
          <article className="book-card">
            {!unmapped && (
              <div className="book-controls">
                <div className="eyebrow">
                  {section?.id === "preface" ? "Đầu sách" : "Chương " + selected.chapter}
                  {section?.id && section.id !== "preface" ? " · " + section.id : ""}
                </div>
                <button
                  className="quiet"
                  aria-pressed={!!marked}
                  onClick={() => {
                    hold(selected, page);
                    update({ id: selected.key, pdf: page, marked: !marked });
                  }}
                >
                  <Bookmark size={16} fill={marked ? "currentColor" : "none"} />
                  {marked ? "Bỏ đánh dấu" : "Đánh dấu"}
                </button>
              </div>
            )}
            <h2 tabIndex={-1}>{unmapped ? "Trang PDF " + page : title(selected)}</h2>
            {alternatives.length > 1 && !unmapped && (
              <label className="book-alternates">
                Vị trí tìm thấy trong mục
                <select
                  className="field"
                  value={unit?.doc_id}
                  onChange={(e) => {
                    const chosen = alternatives.find((u) => u.doc_id === e.target.value);
                    if (!chosen) return;
                    const pdf = chosen.spans[0].pdf;
                    setAlternate(chosen);
                    hold(selected, pdf);
                    update({ id: selected.key, pdf });
                  }}
                >
                  {alternatives.map((u, index) => (
                    <option key={u.doc_id} value={u.doc_id}>
                      {index + 1}. {locator(u)}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {original ? (
              <Suspense fallback={<span role="status">Đang mở trình đọc…</span>}>
                {active && (
                  <OriginalBook
                    page={page}
                    change={turn}
                    spans={shown?.spans}
                    dimensions={catalog.dimensions}
                  />
                )}
              </Suspense>
            ) : (
              <>
                {section?.id === String(selected.chapter) &&
                  groups[selected.chapter - 1]?.overview && (
                    <details className="chapter-intro">
                      <summary>Mục tiêu chương</summary>
                      <p>{groups[selected.chapter - 1].overview}</p>
                    </details>
                  )}
                {section?.study && <p className="study-body">{section.study}</p>}
                {section?.toc_number && section.toc_number !== section.id && (
                  <p className="sub">Số trong mục lục bản in · {section.toc_number}</p>
                )}
                {section?.example && (
                  <div className="study-example">
                    <strong>Ví dụ</strong>
                    <p>{section.example}</p>
                  </div>
                )}
                <button
                  className="book-location"
                  disabled={fixture}
                  onClick={() => {
                    readOriginal();
                    showCard();
                  }}
                >
                  {ground}
                  {!fixture && " · Xem bản gốc"}
                </button>
                <p className="sub">
                  {fixture
                    ? "Dữ liệu mô phỏng"
                    : "Phần diễn giải do nhóm biên soạn. " +
                      (location ? reviewLabel(location) : "Cần đối chiếu bản in") +
                      ". Khi áp dụng luật, kiểm tra văn bản hiện hành."}
                </p>
              </>
            )}
            {!unmapped && (
              <>
                <div className="book-controls">
                  <button
                    className="primary"
                    onClick={() =>
                      ask(
                        "Giải thích " +
                          title(selected) +
                          (section && section.id !== "preface" ? " (mục " + section.id + ")" : "") +
                          (query ? ", tập trung vào “" + query + "”" : "") +
                          " trong chủ đề “" +
                          selected.label +
                          "” và cho một ví dụ.",
                      )
                    }
                  >
                    Hỏi về mục này <ArrowRight size={15} />
                  </button>
                  <button
                    className="quiet"
                    disabled={position < 1}
                    onClick={() => {
                      select(all[position - 1].chapter - 1, all[position - 1]);
                      showCard();
                    }}
                  >
                    Mục trước
                  </button>
                  <button
                    className="quiet"
                    disabled={position < 0 || position + 1 >= all.length}
                    onClick={() => {
                      select(all[position + 1].chapter - 1, all[position + 1]);
                      showCard();
                    }}
                  >
                    Mục sau
                  </button>
                </div>
                <label className="book-notes">
                  Ghi chú riêng
                  <textarea
                    className="field"
                    rows={3}
                    maxLength={4000}
                    placeholder="Ghi lại điều cần nhớ…"
                    key={selected.key}
                    value={memory.notes[selected.key] ?? ""}
                    onFocus={() => {
                      hold(selected, page);
                      editNote(selected.key);
                    }}
                    onBlur={() => {
                      editNote("");
                      reader?.flush();
                    }}
                    onChange={(e) => update({ id: selected.key, pdf: page, note: e.target.value })}
                  />
                </label>
                <p className="sub" role="status">
                  {reader
                    ? reader.queue.issue
                      ? "Chưa lưu thay đổi. Xem thông báo phía trên mục lục."
                      : reader.queue.dirty
                        ? reader.deferred ? "Sẽ tự lưu sau khi nhận xong bài. Hãy giữ tab này mở." : "Đang lưu…"
                        : readerStorageNotice(profile)
                    : unavailable
                      ? "Không thể lưu trên thiết bị này."
                      : "Chỉ lưu trong trình duyệt này. Đăng xuất có thể xóa ghi chú và tiến độ."}
                </p>
                <details>
                  <summary className="sub">Thông tin nguồn</summary>
                  <p className="sub">
                    {byline} · {catalog.edition?.publisher} · {ground}
                  </p>
                  {location && (
                    <p className="sub">
                      {location.doc_id} · SHA-256 {location.sha256}
                    </p>
                  )}
                </details>
              </>
            )}
          </article>
        </div>
      )}
    </div>
  );
}
