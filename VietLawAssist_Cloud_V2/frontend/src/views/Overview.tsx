import { useEffect, useState } from "react";
import { ArrowUpRight, BookOpen, ChevronRight, History, Plus } from "lucide-react";
import { accounts, localDate } from "@/api/account";
import { describeError } from "@/api/client";
import { useWorkspaceSessions } from "@/context/WorkspaceSessionContext";
import { routes, type Go } from "@/components/AppSidebar";
import { PracticeDownload } from "@/components/PracticeDownload";
import Court from "@/components/Court";
import { examples, focusEditor } from "./reasoning/constants";
import { useResource } from "./useResource";

export function ReviewLoader({
  id,
  back,
  done,
}: {
  id: number;
  back: () => void;
  done: () => void;
}) {
  const { openSaved } = useWorkspaceSessions();
  const [error, fail] = useState("");
  const [attempt, retry] = useState(0);
  useEffect(() => {
    let current = true;
    fail("");
    openSaved(id, () => current)
      .then(() => {
        if (current) done();
      })
      .catch((e) => {
        if (current) fail(describeError(e));
      });
    return () => {
      current = false;
    };
  }, [id, attempt]);
  return (
    <section className="library">
      {error ? (
        <div className="callout" role="alert">
          {error}
          <button className="quiet" onClick={() => retry((x) => x + 1)}>
            Thử lại
          </button>
          <button className="quiet" onClick={back}>
            Về Tổng quan
          </button>
        </div>
      ) : (
        <p role="status">Đang mở bài đã lưu…</p>
      )}
    </section>
  );
}

export function Overview({ go }: { go: Go }) {
  const { profile, create } = useWorkspaceSessions();
  const [all, toggle] = useState(false);
  const { data, status, refresh } = useResource(accounts.recent);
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
          <button className="quiet" onClick={refresh}>
            Làm mới
          </button>
        </div>
        <p className="sub">
          Lịch sử riêng của bạn được lưu {profile?.retention_days} ngày kể từ lần cập nhật cuối.
        </p>
        {status}
        {data && (
          <div className="recent">
            {!data.length && (
              <p className="sub">Bài đầu tiên sẽ xuất hiện ở đây khi lưu thành công.</p>
            )}
            {data.slice(0, all ? data.length : 3).map((row) => (
              <button key={row.id} onClick={() => go("/review/" + row.id)}>
                <History size={17} />
                <strong>{row.title || "Bài đã lưu"}</strong>
                <span className="sub">
                  Cập nhật {localDate(row.updated_at)} · Lưu đến {localDate(row.expires_at)}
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
      <div className="section-head">
        <h2>Ôn theo dạng bài</h2>
        <PracticeDownload />
      </div>
      <div className="examples">
        {examples.map(({ title, hint, theme, icon: Icon, query, mode }) => (
          <button className="example" key={title} onClick={() => start(query, mode)}>
            <span className={"tile " + theme}>
              <Icon />
            </span>
            <ArrowUpRight className="arrow" size={16} />
            <strong>{title}</strong>
            <span className="sub">{hint}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
