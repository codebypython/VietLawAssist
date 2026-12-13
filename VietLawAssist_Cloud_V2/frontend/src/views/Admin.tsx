import { useState } from "react";
import { bookTrace, catalogKind, locator, type Catalog } from "@/context/textbook";
import { accounts, localDate, type Operation } from "@/api/account";
import { describeError } from "@/api/client";
import { useResource } from "./useResource";
import { sourceOnlyCount } from "./admin-stats";
import LegalMarkdownRenderer from "@/components/LegalMarkdownRenderer";
const actions = { lock: "Khóa", unlock: "Mở khóa", revoke: "Thu hồi phiên" };
const results = { lock: "Đã khóa", unlock: "Đã mở khóa", revoke: "Đã thu hồi phiên của" };
const states: Record<string, string> = {
  live: "Đã tích hợp",
  active: "Đã tích hợp",
  research: "Nghiên cứu",
  experimental: "Thử nghiệm",
  offline: "Ngoại tuyến",
  planned: "Dự kiến",
};
type Report = Awaited<ReturnType<typeof accounts.admin>>["reports"][number];

function CatalogSummary({ book }: { book?: Catalog }) {
  if (!book) return <p className="sub">Máy chủ chưa báo cáo trạng thái giáo trình 2023.</p>;
  const kind = catalogKind(book);
  if (!kind)
    return (
      <p className="sub">
        Chưa thể xác nhận số liệu giáo trình. Hãy kiểm tra phiên bản trên máy chủ.
      </p>
    );
  const descriptions = {
    catalog: "Có thể tra cứu mục và vị trí trang. Chưa bật giáo trình cho AI.",
    offline: "Truy xuất trên máy. Xem từng phản hồi được chia sẻ để đối chiếu nguồn.",
    private_modal: "Thử nghiệm riêng trên Modal. Xem từng phản hồi được chia sẻ để đối chiếu nguồn.",
    fixture: "Dữ liệu dùng để kiểm tra giao diện.",
  };
  return (
    <>
      <h2>
        {book.mode === "fixture" ? "Học liệu mô phỏng" : "Giáo trình Pháp luật đại cương 2023"}
      </h2>
      <p>{descriptions[book.mode]}</p>
      {kind === "guide" ? (
        <>
          <p>{book.chapters} chương · {book.study_sections} mục học tập · {book.pages} trang PDF</p>
          <p className="sub">
            Phần diễn giải và ví dụ do nhóm biên soạn. Sinh viên mở PDF cá nhân trong trình duyệt.
          </p>
        </>
      ) : (
        <p>
          {book.chapters} chương · {book.pages} trang · {book.chunks.toLocaleString("vi-VN")} đoạn ·{" "}
          {book.pending.toLocaleString("vi-VN")} chờ rà
        </p>
      )}
      <p className="sub">Nguồn học thuật. Kiểm tra hiệu lực luật riêng.</p>
      <details style={{ overflowWrap: "anywhere" }}>
        <summary>Đối chiếu phiên bản</summary>
        <p>SHA-256 bản gốc · {book.source_sha256}</p>
        <p>SHA-256 {kind === "guide" ? "học liệu" : "dữ liệu"} · {book.corpus_sha256}</p>
      </details>
    </>
  );
}

function SharedReport({ item }: { item: Report }) {
  const [expanded, setExpanded] = useState(false);
  const book =
    expanded && item.query && item.answer ? bookTrace(item.textbook298, item.answer) : undefined;
  const supplied = book?.prompted
    ? new Set(book.hits.filter((hit) => hit.prompt_sha256).map((hit) => hit.doc_id)).size
    : 0;
  return (
    <details className="report" onToggle={(event) => setExpanded(event.currentTarget.open)}>
      <summary>
        {localDate(item.created_at)} · {item.message}
      </summary>
      {expanded &&
        (item.query && item.answer ? (
          <>
            <p className="prose-text">{item.query}</p>
            <LegalMarkdownRenderer content={item.answer} />
            {book && (
              <div className="callout">
                <strong>{book.mode === "fixture" ? "Mô phỏng" : "Giáo trình 2023"}</strong>
                <p>
                  {book.hits.length} đoạn tìm thấy ·{" "}
                  {supplied
                    ? "Đầu vào mô hình có " + supplied + " đoạn kèm mã đối chiếu"
                    : book.prompted
                      ? "Thiếu mã đối chiếu đầu vào"
                      : "Chưa cấp ngữ cảnh"} ·{" "}
                  {book.citations.length} trích dẫn khớp
                </p>
                {book.citations.map((u) => (
                  <p
                    key={u.doc_id + ":" + u.answer_start + ":" + u.answer_end}
                    style={{ overflowWrap: "anywhere" }}
                  >
                    {u.section_title} · {locator(u)} · {u.doc_id}
                  </p>
                ))}
                <p className="sub">
                  Phiên bản {book.corpus_sha256.slice(0, 12)} · Chưa xác minh trang
                </p>
              </div>
            )}
          </>
        ) : (
          <p>Không chia sẻ nội dung bài.</p>
        ))}
    </details>
  );
}

export default function Admin() {
  const { data, refresh, status } = useResource(accounts.admin);
  const [busy, wait] = useState(false);
  const [message, notify] = useState("");
  async function change(user: { id: string; username: string }, op: Operation) {
    if (busy || !window.confirm(actions[op] + " cho tài khoản " + user.username + "?")) return;
    wait(true);
    notify("");
    try {
      await accounts.operate(user.id, op);
      notify(results[op] + " " + user.username + ".");
      refresh();
    } catch (e) {
      notify(describeError(e));
    } finally {
      wait(false);
    }
  }
  const s = data?.stats;
  const references = s && sourceOnlyCount(s);
  const book = data?.textbook298;
  return (
    <main className="admin-page page" id="content">
      <div className="library">
        <div className="eyebrow">VietLaw · Quản trị</div>
        <div className="section-head">
          <h1>Tổng quan hệ thống</h1>
          <button className="soft" disabled={busy} onClick={refresh}>
            Làm mới
          </button>
        </div>
        {status}
        {message && (
          <p role="status" className="callout">
            {message}
          </p>
        )}
        {s && data && (
          <>
            <nav className="admin-sections" aria-label="Mục quản trị">
              <a href="#textbook">Giáo trình</a>
              <a href="#accounts">Tài khoản ({data.accounts.length})</a>
              <a href="#research">Nghiên cứu</a>
              <a href="#experiments">Thực nghiệm</a>
              <a href="#reports">Phản hồi đã chia sẻ ({data.reports.length})</a>
            </nav>
            <dl className="measurements">
              <div>
                <dt className="sub">Lượt hỏi</dt>
                <dd>{s.requests}</dd>
                {references !== undefined && (
                  <dd className="source-only-count sub">
                    {references.toLocaleString("vi-VN")} lượt chỉ có căn cứ tham khảo
                  </dd>
                )}
              </div>
              {Object.entries({
                "Tỷ lệ lỗi": s.requests
                  ? ((100 * s.errors) / s.requests).toLocaleString("vi-VN", {
                      maximumFractionDigits: 1,
                    }) + "%"
                  : "Chưa có",
                "Cảnh báo": s.warnings,
                "Phản hồi P95":
                  s.requests && s.p95_ms != null
                    ? (s.p95_ms / 1000).toLocaleString("vi-VN") + " giây"
                    : "Chưa đo",
                "Điều luật": s.articles,
                "Đoạn học liệu trong kho cơ sở": s.textbooks,
              }).map(([key, value]) => (
                <div key={key}>
                  <dt className="sub">{key}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
            </dl>
            {s.scope && <p className="sub mt-3">{s.scope}</p>}
            <section id="textbook" tabIndex={-1} className="admin-catalog" aria-label="Nguồn giáo trình">
              <CatalogSummary book={book} />
            </section>
            <h2 id="accounts" tabIndex={-1}>
              Tài khoản sinh viên
            </h2>
            {!data.accounts.length && <p className="sub">Chưa có người đăng ký.</p>}
            {data.accounts.map((user) => (
              <div className="admin-row" key={user.id}>
                <strong>{user.username}</strong>
                <span className={user.locked ? "caution" : "good"}>
                  {user.locked ? "Đã khóa" : "Đang hoạt động"}
                </span>
                <div className="actions">
                  <button
                    className="soft"
                    disabled={busy}
                    onClick={() => change(user, user.locked ? "unlock" : "lock")}
                  >
                    {user.locked ? "Mở khóa" : "Khóa"}
                  </button>
                  <button className="quiet" disabled={busy} onClick={() => change(user, "revoke")}>
                    Thu hồi phiên
                  </button>
                </div>
              </div>
            ))}
            <h2 id="research" tabIndex={-1}>
              Nghiên cứu và công nghệ
            </h2>
            <p className="sub">
              Trạng thái theo cấu hình máy chủ. Khả năng phản hồi của mô hình phụ thuộc từng lượt hỏi.
            </p>
            <div className="study-list">
              {data.research.map((item, i) => (
                <article key={i}>
                  <span className="sub">{states[item.status] || item.status}</span>
                  <h3>{item.title}</h3>
                  <p>{item.description}</p>
                </article>
              ))}
            </div>
            <h2 id="experiments" tabIndex={-1}>
              Kết quả thực nghiệm
            </h2>
            {!data.experiments.length && (
              <p className="sub">Chưa có phép đo được công bố cho bản này.</p>
            )}
            {data.experiments.map((item, i) => (
              <article key={i}>
                <h3>{item.title}</h3>
                <p className="sub">{states[item.status] || item.status}</p>
                <p>{item.description}</p>
              </article>
            ))}
            <h2 id="reports" tabIndex={-1}>
              Phản hồi sinh viên
            </h2>
            <p className="sub">Chỉ hiển thị nội dung bài khi sinh viên đồng ý chia sẻ lượt đó.</p>
            {!data.reports.length && <p className="sub">Chưa có bài được chia sẻ.</p>}
            {data.reports.map((item) => (
              <SharedReport item={item} key={item.id} />
            ))}
          </>
        )}
      </div>
    </main>
  );
}
