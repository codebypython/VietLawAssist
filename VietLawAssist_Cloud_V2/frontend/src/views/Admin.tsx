import { useState } from "react";
import { accounts, localDate, type Operation } from "@/api/account";
import { describeError } from "@/api/client";
import { useResource } from "./useResource";
import LegalMarkdownRenderer from "@/components/LegalMarkdownRenderer";
const actions = { lock: "Khóa", unlock: "Mở khóa", revoke: "Thu hồi phiên" };
const results = { lock: "Đã khóa", unlock: "Đã mở khóa", revoke: "Đã thu hồi phiên của" };
const states: Record<string, string> = {
  live: "Đang chạy",
  active: "Đang chạy",
  research: "Nghiên cứu",
  experimental: "Thử nghiệm",
  offline: "Ngoại tuyến",
  planned: "Dự kiến",
};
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
            <dl className="measurements">
              {Object.entries({
                "Lượt hỏi": s.requests,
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
                "Mục giáo trình": s.textbooks,
              }).map(([key, value]) => (
                <div key={key}>
                  <dt className="sub">{key}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
            </dl>
            {s.scope && <p className="sub mt-3">{s.scope}</p>}
            <h2>Tài khoản sinh viên</h2>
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
            <h2>Nghiên cứu và công nghệ</h2>
            <div className="study-list">
              {data.research.map((item, i) => (
                <article key={i}>
                  <span className="sub">{states[item.status] || item.status}</span>
                  <h3>{item.title}</h3>
                  <p>{item.description}</p>
                </article>
              ))}
            </div>
            <h2>Kết quả thực nghiệm</h2>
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
            <h2>Phản hồi sinh viên</h2>
            <p className="sub">Chỉ hiển thị nội dung bài khi sinh viên đồng ý chia sẻ lượt đó.</p>
            {data.reports.map((item) => (
              <details key={item.id} className="report">
                <summary>
                  {localDate(item.created_at)} · {item.message}
                </summary>
                {item.query && item.answer ? (
                  <>
                    <p className="prose-text">{item.query}</p>
                    <LegalMarkdownRenderer content={item.answer} />
                  </>
                ) : (
                  <p>Không chia sẻ nội dung bài.</p>
                )}
              </details>
            ))}
          </>
        )}
      </div>
    </main>
  );
}
