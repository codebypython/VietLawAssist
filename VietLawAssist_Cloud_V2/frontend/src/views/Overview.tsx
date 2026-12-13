import { useState } from "react";
import { BookOpen, ChevronRight, History, Plus } from "lucide-react";
import { accounts, localDate } from "@/api/account";
import { idleExpiryDays } from "@/context/retention";
import { readHistoryWhileSaving } from "@/context/reconnect";
import { useWorkspaceSessions } from "@/context/WorkspaceSessionContext";
import { routes, type Go } from "@/components/AppSidebar";
import { ExamplePicker, type ExampleSet } from "./reasoning/ExamplePicker";
import Court from "@/components/Court";
import { focusEditor } from "./reasoning/constants";
import { useResource } from "./useResource";

export function ReviewLoader({
  id,
  back,
  done,
}: {
  id: number | string;
  back: () => void;
  done: () => void;
}) {
  const { openSaved } = useWorkspaceSessions();
  const { error, status } = useResource(async (signal, report) => {
    report(typeof id === "string" ? "Đang tìm lại lượt vừa gửi" : "Đang mở bài đã lưu");
    await openSaved(id, signal, report);
    if (!signal.aborted) done();
  }, String(id));
  return (
    <section className="library">
      {status}
      {error && (
        <button className="quiet" onClick={back}>
          Về Tổng quan
        </button>
      )}
    </section>
  );
}

export function Overview({ go, exampleSet }: { go: Go; exampleSet: ExampleSet }) {
  const { profile, create, pendingSession, select } = useWorkspaceSessions();
  const [all, toggle] = useState(false);
  const idleDays = idleExpiryDays(profile);
  const { data, status, refresh } = useResource(
    (signal, report) =>
      pendingSession
        ? Promise.resolve([])
        : readHistoryWhileSaving(() => accounts.recent(signal), signal, report),
    pendingSession?.id,
  );
  function start(query = "", mode = "AUTO") {
    create(query, mode);
    go("/");
    focusEditor();
  }
  return (
    <div className="library overview">
      <section className="hero">
        <Court />
        <div className="intro">
          <div className="eyebrow">
            <BookOpen size={16} />
            Pháp luật đại cương · DUT
          </div>
          <h1>Chào {profile?.username}</h1>
          <p>Bắt đầu từ một đề mới hoặc tiếp tục bài đang học.</p>
          <button className="primary" onClick={() => start()}>
            <Plus size={17} />
            Giải đề mới
          </button>
        </div>
      </section>
      <nav className="quick-tools" aria-label="Công cụ học tập">
        {routes.slice(1).map(({ name, path, icon: Icon }) => (
          <button key={path} className="soft" onClick={() => go(path)}>
            <Icon size={17} />
            {name}
          </button>
        ))}
      </nav>
      <section>
        <div className="section-head">
          <h2>Bài gần đây</h2>
          {pendingSession ? (
            <button className="quiet" onClick={() => {
              select(pendingSession.id);
              go("/");
            }}>
              Về bài đang giải
            </button>
          ) : (
            <button className="quiet" onClick={refresh}>
              Làm mới
            </button>
          )}
        </div>
        <p className="sub">
          Bài riêng tư được lưu tối đa {profile?.retention_days} ngày kể từ lần cập nhật cuối.
          {idleDays !== null && (
            <> Lịch sử có thể mất sau {idleDays} ngày không truy cập. Hãy tải bài cần giữ.</>
          )}
        </p>
        {pendingSession ? (
          <p className="sub" role="status">Đang chờ phản hồi. Danh sách sẽ tự cập nhật khi lưu xong.</p>
        ) : status}
        {!pendingSession && data && (
          <div className="recent">
            {!data.length && (
              <p className="sub">Bài đầu tiên sẽ xuất hiện ở đây khi lưu thành công.</p>
            )}
            {data.slice(0, all ? data.length : 3).map((row) => (
              <button key={row.id} onClick={() => go("/review/" + row.id)}>
                <History size={17} />
                <strong>{row.title || "Bài đã lưu"}</strong>
                <span className="sub">
                  Cập nhật {localDate(row.updated_at)} · Dự kiến xóa {localDate(row.expires_at)}
                </span>
                <ChevronRight size={16} />
              </button>
            ))}
            {data.length > 3 && (
              <button className="quiet" onClick={() => toggle(!all)}>
                {all ? "Thu gọn" : "Xem tất cả (" + data.length + ")"}
              </button>
            )}
          </div>
        )}
      </section>
      <ExamplePicker selection={exampleSet} heading="Ôn theo dạng bài" choose={start} />
    </div>
  );
}
