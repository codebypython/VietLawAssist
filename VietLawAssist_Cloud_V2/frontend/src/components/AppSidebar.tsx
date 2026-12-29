import { useRef, useState } from "react";
import {
  BookOpen,
  BookText,
  Download,
  Ellipsis,
  FilePenLine,
  History,
  MessageSquare,
  Pin,
  Scale,
  Search,
  SquarePen,
  Trash2,
  Upload,
  Activity,
  LayoutDashboard,
} from "lucide-react";
import { useWorkspaceSessions } from "@/context/WorkspaceSessionContext";
import { sessionMatchesModelFilter, type HistoryModelFilter, type Session } from "@/context/history";
import { DelayedTooltip } from "@/components/ui/DelayedTooltip";
import { DownloadConfirmDialog } from "@/components/DownloadConfirmDialog";
import { describeError } from "@/api/client";
import { Dialog, DialogContent, DialogTitle, DialogDescription } from "./ui/dialog";
import { focusEditor, modes } from "@/views/reasoning/constants";

export const routes = [
  { path: "/", name: "Giải đề", icon: SquarePen },
  { path: "/corpus", name: "Tra cứu luật", icon: BookText },
  { path: "/curriculum", name: "Giáo trình", icon: BookOpen },
  { path: "/telemetry", name: "Hệ thống", icon: Activity },
];
export type Go = (path: string) => void;
function SessionDialog({ s, close }: { s: Session; close: () => void }) {
  const { patch, remove, portal } = useWorkspaceSessions();
  const [title, set] = useState(s.title);
  const [confirm, ask] = useState(false);
  const [error, fail] = useState("");
  const [busy, wait] = useState(false);
  const [localOnly, local] = useState(false);
  async function destroy() {
    wait(true);
    try {
      await remove(s, localOnly);
      close();
    } catch (e) {
      fail(describeError(e));
      wait(false);
    }
  }
  return (
    <Dialog
      open
      onOpenChange={(v) => {
        if (!v && !busy) close();
      }}
    >
      <DialogContent>
        <DialogTitle>{confirm ? "Xóa bài học?" : "Quản lý bài học"}</DialogTitle>
        <DialogDescription className="mt-2">
          {portal
            ? "Đổi tên và ghim áp dụng trong tab này."
            : s.serverId
              ? "Lịch sử trên máy này có liên kết phiên máy chủ."
              : "Bài chỉ lưu trong trình duyệt này."}
        </DialogDescription>
        {confirm ? (
          <div className="stack">
            <p className="line-title">{s.title}</p>
            {s.serverId && !portal && (
              <label>
                <input
                  type="checkbox"
                  disabled={busy}
                  checked={localOnly}
                  onChange={(e) => local(e.target.checked)}
                />{" "}
                Chỉ xóa bản lưu trên máy này
              </label>
            )}
            <p>
              {s.serverId && !localOnly
                ? "Xóa cả phiên máy chủ và bản trên máy. "
                : "Xóa lịch sử và bản nháp trên máy. "}
              Bạn không thể hoàn tác.
            </p>
            {error && (
              <div role="alert" className="caution">
                {error} Bản trên máy vẫn được giữ.
              </div>
            )}
            <div className="actions">
              <button className="soft" autoFocus disabled={busy} onClick={() => ask(false)}>
                Quay lại
              </button>
              <button className="danger" disabled={busy} onClick={destroy}>
                {busy ? "Đang xóa…" : "Xác nhận xóa"}
              </button>
            </div>
          </div>
        ) : (
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              if (title.trim()) {
                patch({ title: title.trim(), custom: true }, s.id);
                close();
              }
            }}
          >
            <label>
              Tên bài học
              <input className="field" value={title} onChange={(e) => set(e.target.value)} />
            </label>
            <div className="actions">
              <button className="primary" disabled={!title.trim()}>
                Lưu tên
              </button>
              <button
                type="button"
                className="quiet"
                onClick={() => {
                  patch({ pinned: !s.pinned }, s.id);
                  close();
                }}
              >
                <Pin />
                {s.pinned ? "Bỏ ghim" : "Ghim bài"}
              </button>
              <button
                type="button"
                className="quiet bad"
                onClick={() => ask(true)}
                disabled={s.turns.some((t) => t.state === "waiting")}
              >
                <Trash2 />
                Xóa bài
              </button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
export default function AppSidebar({
  path,
  go,
  ready,
}: {
  path: string;
  go: Go;
  ready?: boolean | "demand";
}) {
  const {
    active,
    sessions,
    select,
    create,
    profile,
    portal,
    exportAllHistory,
    importHistory,
    clearLocalHistory,
    reloadFromStorage,
    remoteSyncNotice,
    clearRemoteSyncNotice,
    storageInfo,
  } = useWorkspaceSessions();
  const [edit, manage] = useState<Session | null>(null);
  const [searchTerm, setSearchTerm] = useState("");
  const [modeFilter, setModeFilter] = useState("ALL");
  const [modelFilter, setModelFilter] = useState<HistoryModelFilter>("ALL");
  const [historyNotice, setHistoryNotice] = useState("");
  const [confirmClearAll, setConfirmClearAll] = useState(false);
  const [confirmBackupOpen, setConfirmBackupOpen] = useState(false);
  const importInputRef = useRef<HTMLInputElement | null>(null);
  const normalizedSearch = searchTerm.trim().toLowerCase();
  const list = sessions
    .filter((s) => s.custom || s.pinned || s.draft || s.turns.length)
    .filter((s) => {
      if (modeFilter !== "ALL") {
        const hasMode = s.mode === modeFilter || s.turns.some((t) => (t.provenance?.mode || t.mode) === modeFilter);
        if (!hasMode) return false;
      }
      if (!sessionMatchesModelFilter(s, modelFilter)) return false;
      if (!normalizedSearch) return true;
      if (s.title.toLowerCase().includes(normalizedSearch)) return true;
      if (s.draft.toLowerCase().includes(normalizedSearch)) return true;
      return s.turns.some(
        (t) =>
          t.query.toLowerCase().includes(normalizedSearch) ||
          (t.answer && t.answer.toLowerCase().includes(normalizedSearch)),
      );
    })
    .sort((a, b) => Number(b.pinned) - Number(a.pinned));
  return (
    <aside className="side">
      <div className="brand">
        <span>
          <Scale size={23} />
        </span>
        VietLaw
      </div>
      <button
        className="primary new"
        onClick={() => {
          create();
          go("/");
          focusEditor();
        }}
      >
        <FilePenLine />
        Bài mới
      </button>
      <nav aria-label="Học tập">
        {profile && (
          <button
            aria-current={path === "/overview" ? "page" : undefined}
            onClick={() => go("/overview")}
          >
            <LayoutDashboard />
            Tổng quan
          </button>
        )}
        {routes.slice(0, 3).map(({ path: href, name, icon: Icon }, i) => (
          <button
            key={href}
            aria-current={path === href ? "page" : undefined}
            onClick={() => go(href)}
            title={name + " · Alt+" + (i + 1)}
          >
            <Icon />
            {name}
          </button>
        ))}
      </nav>
      <div className="history-head">
        <History size={15} />
        <DelayedTooltip content={storageInfo.scopeLabel} className="min-w-0 flex-1">
          <span className="block truncate">{storageInfo.scopeLabel}</span>
        </DelayedTooltip>
        {!portal && (
          <small className="sub ml-auto text-[11px]">
            {storageInfo.maxSessions
              ? `${storageInfo.sessionCount}/${storageInfo.maxSessions}`
              : `${storageInfo.sessionCount} bài · ${storageInfo.approxKB}KB`}
          </small>
        )}
      </div>
      {!portal && (
        <div className="history-actions mb-1.5 flex items-center gap-1 px-1 text-[11px]">
          <button
            type="button"
            className="quiet small"
            title="Tải xuống toàn bộ lịch sử dạng JSON"
            onClick={() => setConfirmBackupOpen(true)}
          >
            <Download size={12} /> Sao lưu
          </button>
          <DownloadConfirmDialog
            open={confirmBackupOpen}
            onOpenChange={setConfirmBackupOpen}
            title="Sao lưu lịch sử học tập"
            fileName="vietlaw-lich-su.json"
            formatLabel="JSON (.json)"
            description={`Xuất toàn bộ ${storageInfo.sessionCount} bài học đang lưu trên trình duyệt để dự phòng hoặc chuyển sang máy khác.`}
            scopeNote="Chỉ bao gồm nội dung phiên hỏi đáp cục bộ, không chứa mật khẩu hay thông tin thanh toán."
            onConfirm={() => {
              exportAllHistory();
              setHistoryNotice("Đã xuất tệp sao lưu JSON.");
            }}
          />
          <button
            type="button"
            className="quiet small"
            title="Khôi phục lịch sử từ tệp JSON"
            onClick={() => importInputRef.current?.click()}
          >
            <Upload size={12} /> Khôi phục
          </button>
          <input
            ref={importInputRef}
            type="file"
            accept="application/json,.json"
            className="hidden"
            aria-label="Chọn tệp sao lưu lịch sử JSON"
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (!file) return;
              void file.text().then((txt) => {
                try {
                  const count = importHistory(txt);
                  setHistoryNotice(`Đã nhập ${count} bài học từ tệp sao lưu.`);
                } catch (err) {
                  setHistoryNotice(err instanceof Error ? err.message : "Không đọc được tệp sao lưu.");
                }
              });
            }}
          />
          <button
            type="button"
            className="quiet small"
            title="Xóa toàn bộ lịch sử lưu trên trình duyệt cho tài khoản này"
            onClick={() => setConfirmClearAll((v) => !v)}
          >
            <Trash2 size={12} /> Dọn
          </button>
        </div>
      )}
      {confirmClearAll && !portal && (
        <div className="callout mx-1 mb-2 space-y-1.5 p-2 text-xs">
          <p>Xóa hết lịch sử trên máy của phạm vi hiện tại?</p>
          <div className="flex gap-1.5">
            <button
              type="button"
              className="danger small"
              onClick={() => {
                clearLocalHistory();
                setConfirmClearAll(false);
                setHistoryNotice("Đã xóa lịch sử trên máy.");
              }}
            >
              Xóa hết
            </button>
            <button type="button" className="quiet small" onClick={() => setConfirmClearAll(false)}>
              Hủy
            </button>
          </div>
        </div>
      )}
      {historyNotice && (
        <p className="sub mx-1 mb-1 text-[11px]" role="status">
          {historyNotice}
        </p>
      )}
      {!portal && remoteSyncNotice && (
        <div className="history-sync-banner mx-1 mb-1.5 flex items-center justify-between gap-1.5 rounded-md px-2 py-1 text-[11px]" role="status">
          <span className="truncate">{remoteSyncNotice}</span>
          <button
            type="button"
            className="quiet small history-sync-btn"
            onClick={() => {
              reloadFromStorage();
              clearRemoteSyncNotice();
            }}
          >
            Tải lại từ bộ nhớ
          </button>
        </div>
      )}
      <div className="history-filter">
        <div className="history-search-box">
          <Search size={13} aria-hidden="true" />
          <input
            type="search"
            aria-label="Tìm bài đã lưu"
            placeholder="Tìm bài đã lưu..."
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
          />
        </div>
        <div className="history-filter-selects">
          <select
            aria-label="Lọc theo dạng bài"
            value={modeFilter}
            onChange={(e) => setModeFilter(e.target.value)}
          >
            <option value="ALL">Tất cả dạng bài</option>
            {Object.entries(modes)
              .filter(([k]) => k !== "AUTO")
              .map(([k, label]) => (
                <option key={k} value={k}>
                  {label}
                </option>
              ))}
          </select>
          <select
            aria-label="Lọc theo mô hình AI"
            value={modelFilter}
            onChange={(e) => setModelFilter(e.target.value as HistoryModelFilter)}
          >
            <option value="ALL">Tất cả mô hình</option>
            <option value="7B">VietLaw 7B</option>
            <option value="14B">VietLaw 14B</option>
            <option value="COMPARE">So sánh nhiều mô hình</option>
            <option value="BETA">Mô hình Beta / Nhóm</option>
          </select>
        </div>
      </div>
      <div className="history">
        {!list.length && (
          <p>{normalizedSearch || modeFilter !== "ALL" || modelFilter !== "ALL" ? "Không tìm thấy bài phù hợp." : "Bài học của bạn sẽ hiện ở đây."}</p>
        )}
        {list.map((s) => (
          <div key={s.id} className={"session " + (active === s && path === "/" ? "active" : "")}>
            <DelayedTooltip content={s.title} className="session-tooltip min-w-0 flex-1 block">
              <button
                className="session-btn"
                onClick={() => {
                  select(s.id);
                  go("/");
                }}
              >
                {s.pinned ? <Pin /> : <MessageSquare />}
                <span className="session-title">{s.title}</span>
                {s.turns.some((t) => t.state === "waiting") && <i aria-label="Đang nhận" />}
              </button>
            </DelayedTooltip>
            <button className="icon" aria-label={"Quản lý " + s.title} onClick={() => manage(s)}>
              <Ellipsis />
            </button>
          </div>
        ))}
      </div>
      <button
        className="health"
        onClick={() => go("/telemetry")}
        aria-current={path === "/telemetry" ? "page" : undefined}
      >
        <Activity />
        <span>Hệ thống</span>
        <small className={ready === true ? "good" : ready === false ? "caution" : "sub"}>
          {ready === "demand"
            ? "Theo yêu cầu"
            : ready === true
              ? "Sẵn sàng"
              : ready === false
                ? "Cần kiểm tra"
                : "Đang kiểm tra"}
        </small>
      </button>
      {edit && <SessionDialog s={edit} close={() => manage(null)} />}
    </aside>
  );
}
