import { useState } from "react";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "./ui/dialog";
import { routes, type Go } from "./AppSidebar";
import { useWorkspaceSessions } from "@/context/WorkspaceSessionContext";

export default function CommandPalette({ go, close }: { go: Go; close: () => void }) {
  const [q, set] = useState("");
  const { select, sessions } = useWorkspaceSessions();
  const items = [
    ...routes.map((r) => ({ name: r.name, run: () => go(r.path) })),
    ...sessions.map((s) => ({
      name: s.title,
      run: () => {
        select(s.id);
        go("/");
      },
    })),
  ].filter((x) => x.name.toLocaleLowerCase("vi").includes(q.trim().toLocaleLowerCase("vi")));
  return (
    <Dialog open onOpenChange={(v) => !v && close()}>
      <DialogContent>
        <DialogTitle>Tìm nhanh</DialogTitle>
        <DialogDescription className="mt-1">
          Chọn chức năng hoặc bài đã lưu trên máy.
        </DialogDescription>
        <input
          aria-label="Tìm chức năng và bài học"
          className="field my-3"
          placeholder="Tìm theo tên…"
          value={q}
          onChange={(e) => set(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.nativeEvent.isComposing) items[0]?.run();
          }}
        />
        <div className="commands">
          {items.map((item, i) => (
            <button key={i} className="quiet" onClick={item.run}>
              {item.name}
            </button>
          ))}
          {!items.length && <p>Không tìm thấy kết quả.</p>}
        </div>
      </DialogContent>
    </Dialog>
  );
}
