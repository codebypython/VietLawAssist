import { ArrowUp, ChevronDown, Coins, Crown, Lock, LogIn, Scale, Sparkles, Square, Wrench, Zap } from "lucide-react";
import { useLayoutEffect, useRef } from "react";
import { opsApi, type ModelMode } from "@/api/ops";
import { useOpsAuth } from "@/context/OpsAuthContext";
import { useWorkspaceSessions } from "@/context/WorkspaceSessionContext";
import type { CaseAction } from "@/api/types";
import { promptFormatLabel } from "@/lib/displayLabels";
import { modes } from "./constants";

export function QueryComposer() {
  const { active, features, cannotSend, patch, submit, stop, connection, retryConnection, portal, pendingSession, select } =
    useWorkspaceSessions();
  const { opsState, modelMode, setModelMode, compareModelKeys, setCompareModelKeys, openAuthModal, openUpgradeModal } = useOpsAuth();
  const ref = useRef<HTMLTextAreaElement>(null);
  const lastWarmupRef = useRef<number>(0);
  const last = active.turns[active.turns.length - 1];
  const busy = last?.state === "waiting";
  const inheritance = active.mode === "CIVIL_INHERIT" || last?.telemetry?.mode === "CIVIL_INHERIT";

  const opsActive = Boolean(opsState?.ops_enabled);
  const isMaintenance = Boolean(opsActive && opsState?.maintenance_mode);
  const needsAuth = Boolean(opsActive && (!opsState?.authenticated || !opsState?.user));
  const isLocked = Boolean(opsActive && opsState?.authenticated && opsState?.user?.locked);

  const userCaps = opsState?.user?.plan_capabilities;
  const allow14B = !opsActive || !opsState?.authenticated || Boolean(userCaps?.allowed_models?.includes("vietlaw-14b"));
  const allowCompare = !opsActive || !opsState?.authenticated || Boolean(userCaps?.allow_compare);
  const enable7B = opsState?.features?.enable_7b_worker !== false;
  const enable14B = opsState?.features?.enable_14b_worker !== false;
  const enableCompare = opsState?.features?.enable_ab_compare !== false && enable7B && enable14B;

  const availableModels = opsState?.available_models ?? [];
  const customModels = availableModels.filter((m) => m.is_custom);
  const activeCustom = customModels.find((m) => m.id === modelMode);

  const cost14B = userCaps?.cost_14b ?? 2;
  const costCompare = userCaps?.cost_compare ?? 3;
  const activeCost =
    modelMode === "compare"
      ? costCompare
      : modelMode === "vietlaw-14b"
        ? cost14B
        : activeCustom
          ? activeCustom.credit_cost
          : 1;

  const noCredits = Boolean(
    opsActive && opsState?.authenticated && opsState?.user && opsState.user.credits < activeCost,
  );
  const opsBlocked = isMaintenance || isLocked || noCredits;

  function selectModel(next: ModelMode) {
    if (next === "vietlaw-14b" && !allow14B) {
      openUpgradeModal("PLUS");
      return;
    }
    if (next === "compare" && !allowCompare) {
      openUpgradeModal("PRO");
      return;
    }
    setModelMode(next);
  }

  function toggleCompareKey(key: string) {
    const exists = compareModelKeys.includes(key);
    if (exists) {
      if (compareModelKeys.length <= 2) return;
      setCompareModelKeys(compareModelKeys.filter((k) => k !== key));
      return;
    }
    if (compareModelKeys.length >= 4) return;
    setCompareModelKeys([...compareModelKeys, key]);
  }

  function handleSend() {
    if (busy) return;
    if (needsAuth) {
      openAuthModal();
      return;
    }
    if (modelMode === "vietlaw-14b" && !allow14B) {
      openUpgradeModal("PLUS");
      return;
    }
    if (modelMode === "compare" && !allowCompare) {
      openUpgradeModal("PRO");
      return;
    }
    if (opsBlocked) return;
    void submit(undefined, {
      query: active.draft,
      modelType: modelMode,
      compareModelKeys: modelMode === "compare" ? compareModelKeys : undefined,
      clearDraft: true,
    });
  }
  useLayoutEffect(() => {
    // Older browsers still need an explicit height for multiline input.
    if (CSS.supports("field-sizing: content")) return;
    const input = ref.current!;
    input.style.height = "auto";
    input.style.height = input.scrollHeight + "px";
  }, [active.draft, active.id]);
  return (
    <form
      className="composer"
      onSubmit={(e) => {
        e.preventDefault();
        handleSend();
      }}
    >
      {isMaintenance && (
        <div className="callout mb-2 flex items-center gap-2 text-sm" role="status">
          <Wrench size={15} />
          <span>Hệ thống AI đang tạm bảo trì. Bạn vẫn có thể tra cứu luật và xem lịch sử bài đã lưu.</span>
        </div>
      )}
      {!isMaintenance && needsAuth && (
        <div className="callout mb-2 flex flex-wrap items-center justify-between gap-2 text-sm" role="status">
          <span className="flex items-center gap-1.5">
            <LogIn size={15} />
            <span>
              Đăng nhập hoặc đăng ký tài khoản miễn phí (+{opsState?.signup_bonus_credits ?? 5} lượt) để gửi câu hỏi AI.
            </span>
          </span>
          <button type="button" className="soft small" onClick={openAuthModal}>
            Đăng nhập / Đăng ký
          </button>
        </div>
      )}
      {!isMaintenance && isLocked && (
        <div className="callout mb-2 flex items-center gap-2 text-sm" role="alert">
          <Lock size={15} />
          <span>Tài khoản của bạn đã bị khóa bởi quản trị viên. Vui lòng liên hệ hỗ trợ.</span>
        </div>
      )}
      {!isMaintenance && !isLocked && noCredits && (
        <div className="callout mb-2 flex flex-wrap items-center justify-between gap-2 text-sm" role="alert">
          <span className="flex items-center gap-1.5">
            <Coins size={15} />
            <span>
              Ví lượt hỏi không đủ (cần {activeCost} lượt, hiện còn {opsState?.user?.credits ?? 0} lượt).
            </span>
          </span>
          <button type="button" className="soft small" onClick={() => openUpgradeModal("PLUS")}>
            <Crown size={13} /> Nâng cấp gói
          </button>
        </div>
      )}
      {connection === "loading" && (
        <p role="status" className="sub">
          Đang kết nối, bạn có thể soạn đề trước.
        </p>
      )}
      {connection === "failed" && (
        <p role="alert">
          Chưa tải được cấu hình. Bản nháp vẫn ở đây.{" "}
          <button type="button" className="quiet" onClick={retryConnection}>
            Kết nối lại
          </button>
        </p>
      )}
      {connection === "expired" && (
        <p role="alert">
          Phiên đăng nhập đã hết hạn. Hãy sao chép bản nháp trước khi{" "}
          <a className="underline" href="/login">
            đăng nhập lại
          </a>
          .
        </p>
      )}
      {pendingSession && pendingSession.id !== active.id ? (
        <p className="sub" role="status">
          Bạn có thể soạn đề và gửi khi bài trước hoàn tất.{" "}
          <button type="button" className="quiet" onClick={() => select(pendingSession.id)}>
            Về bài đang giải
          </button>
        </p>
      ) : portal && active.draft.trim() && (
        <p className="sub">Nháp chỉ giữ trong tab này. Gửi đề trước khi tải lại hoặc đăng xuất.</p>
      )}
      {opsActive && (
        <div className="mb-2 flex flex-wrap items-center gap-1.5 text-xs" role="group" aria-label="Chọn mô hình AI">
          {enable7B && (
            <button
              type="button"
              className={modelMode === "vietlaw-7b" ? "primary small" : "soft small"}
              onClick={() => selectModel("vietlaw-7b")}
            >
              <Zap size={13} /> 7B Tiêu chuẩn (1 lượt)
            </button>
          )}
          {enable14B && (
            <button
              type="button"
              className={modelMode === "vietlaw-14b" ? "primary small" : "soft small"}
              onClick={() => selectModel("vietlaw-14b")}
              title={!allow14B ? "Nâng cấp gói PLUS hoặc PRO để dùng 14B Chuyên sâu" : undefined}
            >
              {!allow14B ? <Lock size={12} /> : <Sparkles size={13} />} 14B Chuyên sâu ({userCaps?.cost_14b ?? 2} lượt)
            </button>
          )}
          {enableCompare && (
            <button
              type="button"
              className={modelMode === "compare" ? "primary small" : "soft small"}
              onClick={() => selectModel("compare")}
              title={!allowCompare ? "Nâng cấp gói PRO để mở khóa So sánh nhiều mô hình" : undefined}
            >
              {!allowCompare ? <Lock size={12} /> : <Scale size={13} />}{" "}
              {customModels.length > 0 ? `So sánh (${compareModelKeys.length} mô hình)` : "So sánh 7B vs 14B"} ({costCompare} lượt)
            </button>
          )}
          {customModels.map((cm) => (
            <button
              key={cm.id}
              type="button"
              className={modelMode === cm.id ? "primary small" : "soft small"}
              onClick={() => selectModel(cm.id)}
              title={`${cm.label}${cm.author ? ` · ${cm.author}` : ""} (${promptFormatLabel(cm.prompt_format)})`}
            >
              <Zap size={12} /> {cm.label} ({cm.credit_cost} lượt)
            </button>
          ))}
        </div>
      )}
      {opsActive && modelMode === "compare" && allowCompare && availableModels.length >= 3 && (
        <div className="mb-2 flex flex-wrap items-center gap-1.5 rounded-lg border border-white/10 bg-black/15 px-2.5 py-1.5 text-xs">
          <span className="sub mr-1">Chọn 2–4 mô hình so sánh:</span>
          {availableModels.map((m) => {
            const checked = compareModelKeys.includes(m.id);
            const disabled = (!checked && compareModelKeys.length >= 4) || (checked && compareModelKeys.length <= 2);
            return (
              <button
                key={m.id}
                type="button"
                disabled={disabled}
                className={checked ? "primary small" : "soft small"}
                onClick={() => toggleCompareKey(m.id)}
              >
                {checked ? "✓ " : ""}{m.label}
              </button>
            );
          })}
        </div>
      )}
      <textarea
        aria-label="Đề bài hoặc câu hỏi"
        ref={ref}
        rows={last ? 2 : 3}
        id="workspace-composer-input"
        placeholder={
          last
            ? "Hỏi tiếp hoặc bổ sung dữ kiện cho bài này…"
            : "Nhập đề bài hoặc câu hỏi pháp luật của bạn…"
        }
        value={active.draft}
        onFocus={() => {
          if (!opsState?.authenticated || !opsState?.auto_warmup_on_focus) return;
          const now = Date.now();
          if (now - lastWarmupRef.current > 120000) {
            lastWarmupRef.current = now;
            const target = modelMode === "vietlaw-14b" && allow14B ? "vietlaw-14b" : "vietlaw-7b";
            void opsApi.warmup(target);
          }
        }}
        onChange={(e) => patch({ draft: e.target.value })}
        onKeyDown={(e) => {
          if (
            e.key === "Enter" &&
            !e.shiftKey &&
            !e.nativeEvent.isComposing &&
            !window.matchMedia("(pointer:coarse)").matches
          ) {
            e.preventDefault();
            if (!busy && !e.repeat) handleSend();
          }
        }}
      />
      <div className="composer-tools">
        <label className="picker">
          <Sparkles size={16} />
          <select
            aria-label="Dạng bài"
            value={active.mode}
            onChange={(e) => patch({ mode: e.target.value, action: "auto" })}
          >
            {Object.entries(modes).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
          <ChevronDown size={15} />
        </label>
        {inheritance && last && features.inheritance_follow_up !== false && (
          <label className="picker">
            <select
              aria-label="Xử lý đề thừa kế"
              value={active.action}
              onChange={(e) => patch({ action: e.target.value as CaseAction })}
            >
              <option value="auto">Tự nhận diện</option>
              <option value="continue">Bổ sung đề</option>
              <option value="new">Đề độc lập</option>
            </select>
            <ChevronDown size={15} />
          </label>
        )}
        {!inheritance && <span className="keys">Shift + Enter xuống dòng</span>}
        {busy ? (
          <button type="button" key="stop" className="soft stop" onClick={stop}>
            <Square size={14} />
            Ngắt nhận
          </button>
        ) : (
          <button
            type="submit"
            key="send"
            className="primary send"
            disabled={cannotSend || opsBlocked || !active.draft.trim()}
          >
            <span>
              {modelMode === "compare"
                ? `So sánh ${compareModelKeys.length} mô hình · ${activeCost} lượt`
                : opsActive
                  ? `${last ? "Gửi" : "Gửi đề"} · ${activeCost} lượt`
                  : last
                    ? "Gửi"
                    : "Gửi đề"}
            </span>
            <ArrowUp size={17} strokeWidth={2.3} />
          </button>
        )}
      </div>
      {inheritance && last && features.inheritance_follow_up === false && (
        <p className="sub">Máy chủ chưa bật ghép dữ kiện. Hãy gửi lại đề đầy đủ.</p>
      )}
      {inheritance &&
        last &&
        features.inheritance_follow_up === undefined &&
        active.action === "continue" && (
          <p className="sub">
            Ghép dữ kiện cần máy chủ hỗ trợ. Nếu chưa bật, hãy gửi lại đề đầy đủ.
          </p>
        )}
    </form>
  );
}
