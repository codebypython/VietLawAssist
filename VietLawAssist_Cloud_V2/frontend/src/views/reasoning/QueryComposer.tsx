import { ArrowUp, Check, Coins, Crown, Lock, LogIn, Scale, Sparkles, Square, Wrench, Zap } from "lucide-react";
import { useLayoutEffect, useRef, useState } from "react";
import { opsApi, type ModelMode } from "@/api/ops";
import { ThemedDropdown } from "@/components/ui/ThemedDropdown";
import { useOpsAuth } from "@/context/OpsAuthContext";
import { useWorkspaceSessions } from "@/context/WorkspaceSessionContext";
import type { CaseAction } from "@/api/types";
import { modelDisplayLabel, promptFormatLabel } from "@/lib/displayLabels";
import { modes } from "./constants";

export function QueryComposer() {
  const { active, features, cannotSend, patch, submit, stop, connection, retryConnection, portal, pendingSession, select } =
    useWorkspaceSessions();
  const { opsState, modelMode, setModelMode, compareModelKeys, setCompareModelKeys, openAuthModal, openUpgradeModal } = useOpsAuth();
  const ref = useRef<HTMLTextAreaElement>(null);
  const lastWarmupRef = useRef<number>(0);
  const [modeMenuOpen, setModeMenuOpen] = useState(false);
  const [modelMenuOpen, setModelMenuOpen] = useState(false);
  const [pendingModelMode, setPendingModelMode] = useState<ModelMode>(modelMode);
  const [pendingCompareKeys, setPendingCompareKeys] = useState<string[]>(compareModelKeys);
  const [inheritMenuOpen, setInheritMenuOpen] = useState(false);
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

  function commitModelSelection() {
    if (pendingModelMode !== modelMode) {
      setModelMode(pendingModelMode);
    }
    const keysChanged =
      pendingCompareKeys.length !== compareModelKeys.length ||
      pendingCompareKeys.some((k, i) => k !== compareModelKeys[i]);
    if (keysChanged) {
      setCompareModelKeys(pendingCompareKeys);
    }
    setModelMenuOpen(false);
  }

  function selectModel(next: ModelMode) {
    if (next === "vietlaw-14b" && !allow14B) {
      setModelMenuOpen(false);
      openUpgradeModal("PLUS");
      return;
    }
    if (next === "compare" && !allowCompare) {
      setModelMenuOpen(false);
      openUpgradeModal("PRO");
      return;
    }
    setPendingModelMode(next);
  }

  const singleModelOptions = [
    ...(enable7B
      ? [{ id: "vietlaw-7b", label: modelDisplayLabel("vietlaw-7b"), cost: 1, locked: false, isBeta: false, isPro: false, title: undefined as string | undefined }]
      : []),
    ...(enable14B
      ? [{
          id: "vietlaw-14b",
          label: modelDisplayLabel("vietlaw-14b"),
          cost: cost14B,
          locked: !allow14B,
          isBeta: false,
          isPro: true,
          title: !allow14B ? "Nâng cấp gói PLUS hoặc PRO để dùng VietLaw 14B - Chuyên sâu" : undefined,
        }]
      : []),
    ...customModels.map((cm) => ({
      id: cm.id,
      label: modelDisplayLabel(cm.id, cm.label),
      cost: cm.credit_cost,
      locked: false,
      isBeta: /beta/i.test(modelDisplayLabel(cm.id, cm.label)) || cm.id.startsWith("team-"),
      isPro: false,
      title: `${modelDisplayLabel(cm.id, cm.label)}${cm.author ? ` · ${cm.author}` : ""} (${promptFormatLabel(cm.prompt_format)})`,
    })),
  ];

  const activeModelTriggerLabel =
    modelMode === "compare"
      ? `So sánh (${compareModelKeys.length} mô hình)`
      : modelDisplayLabel(modelMode, activeCustom?.label);

  const activeModelTriggerIcon =
    modelMode === "compare" ? <Scale size={15} /> : modelMode === "vietlaw-14b" ? <Sparkles size={15} /> : <Zap size={15} />;

  const inheritLabels: Record<CaseAction, string> = {
    auto: "Tự nhận diện",
    continue: "Bổ sung đề",
    new: "Đề độc lập",
  };

  function toggleCompareKey(key: string) {
    const exists = pendingCompareKeys.includes(key);
    if (exists) {
      if (pendingCompareKeys.length <= 2) return;
      setPendingCompareKeys(pendingCompareKeys.filter((k) => k !== key));
      return;
    }
    if (pendingCompareKeys.length >= 4) return;
    setPendingCompareKeys([...pendingCompareKeys, key]);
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
        <ThemedDropdown
          open={modeMenuOpen}
          onOpenChange={(v) => {
            setModeMenuOpen(v);
            if (v) {
              setModelMenuOpen(false);
              setInheritMenuOpen(false);
            }
          }}
          triggerLabel={modes[active.mode] ?? "Tự động nhận diện"}
          triggerIcon={<Sparkles size={15} />}
          triggerAriaLabel="Dạng bài"
          minWidth={230}
        >
          <div className="vl-dropdown-header">Chọn dạng bài</div>
          {Object.entries(modes).map(([key, label]) => {
            const isSelected = active.mode === key;
            return (
              <button
                key={key}
                type="button"
                role="menuitemradio"
                aria-checked={isSelected}
                className={`vl-dropdown-item${isSelected ? " is-active" : ""}`}
                onClick={() => {
                  patch({ mode: key, action: "auto" });
                  setModeMenuOpen(false);
                }}
              >
                <span className="vl-dropdown-item-main">
                  <span>{label}</span>
                </span>
                {isSelected && <Check size={14} className="shrink-0 text-emerald-400" />}
              </button>
            );
          })}
        </ThemedDropdown>

        {opsActive && (
          <ThemedDropdown
            open={modelMenuOpen}
            onOpenChange={(v) => {
              if (v) {
                setPendingModelMode(modelMode);
                setPendingCompareKeys(compareModelKeys);
                setModelMenuOpen(true);
                setModeMenuOpen(false);
                setInheritMenuOpen(false);
              } else {
                commitModelSelection();
              }
            }}
            triggerLabel={activeModelTriggerLabel}
            triggerIcon={activeModelTriggerIcon}
            triggerAriaLabel="Chọn mô hình AI"
            minWidth={300}
            maxWidth={370}
          >
            <div className="vl-dropdown-header flex items-center justify-between">
              <span>Chọn mô hình AI</span>
              <button type="button" className="quiet small" onClick={commitModelSelection}>
                Xong
              </button>
            </div>
            {singleModelOptions.map((opt) => {
              const isSelected = pendingModelMode === opt.id;
              return (
                <button
                  key={opt.id}
                  type="button"
                  role="menuitemradio"
                  aria-checked={isSelected}
                  title={opt.title}
                  className={`vl-dropdown-item${isSelected ? " is-active" : ""}${opt.locked ? " is-locked" : ""}`}
                  onClick={() => selectModel(opt.id)}
                >
                  <span className="vl-dropdown-item-main">
                    {opt.locked ? <Lock size={13} /> : opt.isPro ? <Sparkles size={13} /> : <Zap size={13} />}
                    <span>{opt.label}</span>
                    {opt.isBeta && <span className="vl-dropdown-beta">beta</span>}
                  </span>
                  <span className="vl-dropdown-item-meta">
                    <span className="vl-dropdown-check-slot">
                      {isSelected ? <Check size={14} className="text-emerald-700" /> : null}
                    </span>
                    <span className="vl-dropdown-badge">{opt.cost} lượt</span>
                  </span>
                </button>
              );
            })}

            {enableCompare && (
              <>
                <div className="vl-dropdown-divider" />
                <div className="vl-dropdown-header">So sánh song song</div>
                <button
                  type="button"
                  role="menuitemradio"
                  aria-checked={pendingModelMode === "compare"}
                  title={!allowCompare ? "Nâng cấp gói PRO để mở khóa So sánh nhiều mô hình" : undefined}
                  className={`vl-dropdown-item${pendingModelMode === "compare" ? " is-active" : ""}${!allowCompare ? " is-locked" : ""}`}
                  onClick={() => selectModel("compare")}
                >
                  <span className="vl-dropdown-item-main">
                    {!allowCompare ? <Lock size={13} /> : <Scale size={13} />}
                    <span>So sánh nhiều mô hình (2–4)</span>
                  </span>
                  <span className="vl-dropdown-item-meta">
                    <span className="vl-dropdown-check-slot">
                      {pendingModelMode === "compare" ? <Check size={14} className="text-emerald-700" /> : null}
                    </span>
                    <span className="vl-dropdown-badge">{costCompare} lượt</span>
                  </span>
                </button>

                {pendingModelMode === "compare" && allowCompare && availableModels.length >= 2 && (
                  <div className="vl-compare-checklist">
                    <div className="flex items-center justify-between text-[11px]">
                      <span className="sub">Đã chọn {pendingCompareKeys.length}/4 mô hình:</span>
                      <button type="button" className="quiet small" onClick={commitModelSelection}>
                        Xong
                      </button>
                    </div>
                    {availableModels.map((m) => {
                      const checked = pendingCompareKeys.includes(m.id);
                      const disabled =
                        (!checked && pendingCompareKeys.length >= 4) || (checked && pendingCompareKeys.length <= 2);
                      return (
                        <label key={m.id} className="vl-compare-check-row">
                          <input
                            type="checkbox"
                            checked={checked}
                            disabled={disabled}
                            onChange={() => toggleCompareKey(m.id)}
                          />
                          <span className="flex-1 truncate">{modelDisplayLabel(m.id, m.label)}</span>
                        </label>
                      );
                    })}
                  </div>
                )}
              </>
            )}
          </ThemedDropdown>
        )}

        {inheritance && last && last.state === "done" && features.inheritance_follow_up === true && (
          <ThemedDropdown
            open={inheritMenuOpen}
            onOpenChange={(v) => {
              setInheritMenuOpen(v);
              if (v) {
                setModeMenuOpen(false);
                setModelMenuOpen(false);
              }
            }}
            triggerLabel={inheritLabels[active.action] ?? "Tự nhận diện"}
            triggerAriaLabel="Xử lý đề thừa kế"
            minWidth={170}
          >
            {(["auto", "continue", "new"] as CaseAction[]).map((act) => {
              const isSelected = active.action === act;
              return (
                <button
                  key={act}
                  type="button"
                  role="menuitemradio"
                  aria-checked={isSelected}
                  className={`vl-dropdown-item${isSelected ? " is-active" : ""}`}
                  onClick={() => {
                    patch({ action: act });
                    setInheritMenuOpen(false);
                  }}
                >
                  <span className="vl-dropdown-item-main">
                    <span>{inheritLabels[act]}</span>
                  </span>
                  {isSelected && <Check size={14} className="shrink-0 text-emerald-400" />}
                </button>
              );
            })}
          </ThemedDropdown>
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
    </form>
  );
}
