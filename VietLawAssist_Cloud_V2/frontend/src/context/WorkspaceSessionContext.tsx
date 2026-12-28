import { createContext, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { accounts, type Detail, type Profile } from "@/api/account";
import { modelDisplayLabel } from "@/lib/displayLabels";
import { useOpsAuth } from "./OpsAuthContext";
import { fromServer } from "./remote";
import { createRequestId } from "./chat-metadata";
import { StudyWrites } from "./studyWrites";
import { readPendingRecord } from "./navigation";
import { apiClient, describeError } from "@/api/client";
import { checkSession, issueSession, forgetSession, hasProof } from "@/api/session";
import type { ApiError, Features } from "@/api/types";
import {
  compactSessionsForStorage,
  currentKey,
  exportAllHistoryJson,
  importHistoryJson,
  reconcileDeletedSession,
  reconcileRemoteNotebook,
  localId,
  titleFrom,
  finishTurn,
  mergeSaved,
  savedReply,
  fresh,
  priorHistory,
  localFailure,
  historyPrefix,
  restore,
  restoreScoped,
  serializeNotebook,
  storageKeyForUser,
  type Session,
  type Turn,
} from "./history";

import {
  gatewayError,
  priorSnapshot,
  readHistoryWhileSaving,
  readWithReconnect,
  snapshotDelays,
  waitForStatus,
  withSavedReply,
} from "./reconnect";

async function readSavedReply(
  previous: Session,
  query: string,
  signal: AbortSignal,
  notify: (notice: string) => void,
  confirmedId?: number,
  background = false,
  requestId?: string,
  requireRequestMatch = false,
) {
  const sid = previous.serverId!;
  const read = <T,>(get: () => Promise<T>) => readWithReconnect(get, signal, notify);
  // Keep the extra reads sparse while the original stream is still active.
  const initialDelay = background ? 5000 : 1000;
  const maxDelay = background ? 10000 : 6000;
  const prefix = historyPrefix(previous.turns);
  const priorId = prefix[prefix.length - 1]?.telemetry?.turn_id;
  let staleReads = 0;
  async function waitForPublication() {
    const delay = snapshotDelays[staleReads++];
    if (delay === undefined) return false;
    notify("Đang chờ lịch sử cập nhật. Bạn không cần gửi lại đề");
    await waitForStatus(delay, signal);
    return true;
  }
  let expected = confirmedId;
  if (expected === undefined && hasProof(sid)) {
    const inspect = () => read(() => checkSession(sid, signal));
    let status = await inspect();
    let delay = initialDelay;
    while (status) {
      if (status.pending && status.state === "pending") {
        await waitForStatus(delay, signal);
        delay = Math.min(delay * 2, maxDelay);
      } else if (!priorSnapshot(status, priorId) || !(await waitForPublication())) {
        break;
      }
      status = await inspect();
    }
    if (!status || status.pending || status.state !== "complete" || !status.last_turn_id) return;
    if (priorId && status.last_turn_id <= priorId) return;
    expected = status.last_turn_id;
  }
  const historyRead = <T,>(get: () => Promise<T>) =>
    readHistoryWhileSaving(() => read(get), signal, notify, background ? initialDelay : 750, maxDelay);
  const recordId = previous.recordId ??
    (await readPendingRecord(sid, () => historyRead(() => accounts.recent(signal)), signal, notify))?.id;
  if (!recordId) return;
  for (;;) {
    const data: Detail = await historyRead<Detail>(() => accounts.detail(recordId, signal));
    signal.throwIfAborted();
    if (data.session_id !== sid || data.id !== recordId) return;
    if (
      priorId &&
      data.last_turn_id === priorId &&
      data.turns.length === prefix.length &&
      (expected === undefined || expected > priorId) &&
      data.turns.every((row, i) =>
        row.telemetry?.turn_id === prefix[i].telemetry?.turn_id && row.query === prefix[i].query
      ) &&
      await waitForPublication()
    ) continue;
    if (expected !== undefined && expected !== data.last_turn_id) return;
    const stored = fromServer(data);
    const reply = savedReply(stored, previous, query, data.last_turn_id, requestId, requireRequestMatch);
    if (reply) return { reply, recordId, expiresAt: stored.expiresAt };
    return;
  }
}

function useNotebook() {
  const portal = Boolean(document.getElementById("account-strip"));
  const { opsState } = useOpsAuth();
  const activeStorageKey = useMemo(() => {
    if (portal) return currentKey;
    if (!opsState?.ops_enabled) return currentKey;
    return storageKeyForUser(opsState.authenticated ? opsState.user?.username : null);
  }, [portal, opsState?.ops_enabled, opsState?.authenticated, opsState?.user?.username]);

  const [studyWrites] = useState(() => new StudyWrites());
  const [profile, setProfile] = useState<Profile>();
  const [initial] = useState(() => {
    // Account history is authoritative. Do not copy it to permanent browser storage.
    if (portal) return { ...restore(() => null), snapshot: null };
    let snapshot: string | null = null;
    const data = restore((key) => {
      const raw = localStorage.getItem(key);
      if (key === currentKey) snapshot = raw;
      return raw;
    });
    return { ...data, snapshot };
  });
  const saved = useRef<string | null>(initial.snapshot);
  const activeKeyRef = useRef<string>(currentKey);
  const [storageLocked, setStorageLocked] = useState(initial.locked);
  const [conflict, flagConflict] = useState(false);
  const [remoteSyncNotice, setRemoteSyncNotice] = useState("");
  const [deleteWarning, setDeleteWarning] = useState("");
  const [blocked, setBlocked] = useState<Record<string, boolean>>({});
  const [sessions, setSessions] = useState(initial.sessions);
  const [activeId, select] = useState(initial.activeId);
  const active = sessions.find((s) => s.id === activeId) ?? sessions[0];
  const [warning, warn] = useState(
    initial.locked
      ? "Không đọc được lịch sử. Bản cũ được giữ nguyên, bài mới chỉ lưu trong tab."
      : "",
  );
  const [retrySave, save] = useState(0);
  const [features, setFeatures] = useState<Features>({});
  const [connection, connect] = useState<"loading" | "online" | "failed" | "expired">("loading");
  const [attempt, reload] = useState(0);
  useEffect(() => {
    let current = true;
    const expired = () => {
      current = false;
      requests.current.forEach((ctrl) => ctrl.abort());
      connect("expired");
    };
    window.addEventListener("vietlaw:expired", expired);
    connect("loading");
    // Only the signed-in Portal has an account. Start both requests on that
    // shell, but never enable the editor until both checks have completed.
    Promise.all([apiClient.getHealth(), portal ? accounts.profile() : undefined])
      .then(async ([r, profile]) => {
        if (!current) return;
        const user =
          r.features?.account_history || r.features?.admin_portal
            ? (profile ?? (await accounts.profile()))
            : undefined;
        if (!current) return;
        setProfile(user);
        setFeatures({
          ...r.features,
          request_replay: r.features?.request_replay === true || r.features?.chat_recovery === true,
          feedback: r.features?.feedback ?? !document.getElementById("account-strip"),
        });
        connect("online");
      })
      .catch((e) => {
        if (current) connect(e?.status === 401 ? "expired" : "failed");
      });
    return () => {
      current = false;
      window.removeEventListener("vietlaw:expired", expired);
    };
  }, [attempt]);
  // Unsent account drafts stay in memory. Never block a logout or a login change in another tab.
  const hasDraft = portal && connection === "online" && sessions.some((s) => s.draft.trim());
  useEffect(() => {
    if (!hasDraft) return;
    const warnOnLeave = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = true;
    };
    const stopWarning = () => window.removeEventListener("beforeunload", warnOnLeave);
    const sessionChanged = (event: StorageEvent) => {
      if (event.key === null || event.key === "vietlaw_login_epoch") stopWarning();
    };
    const logout = document.querySelector('#account-strip form[action="/auth/logout"]');
    window.addEventListener("beforeunload", warnOnLeave);
    window.addEventListener("storage", sessionChanged);
    logout?.addEventListener("submit", stopWarning);
    return () => {
      stopWarning();
      window.removeEventListener("storage", sessionChanged);
      logout?.removeEventListener("submit", stopWarning);
    };
  }, [hasDraft]);
  const requests = useRef(new Map<string, AbortController>());
  const deleting = useRef(new Set<string>());
  const feedback = useRef(new Set<string>());
  useEffect(() => {
    if (portal) return;
    if (activeKeyRef.current === activeStorageKey) return;
    requests.current.forEach((ctrl) => ctrl.abort());
    requests.current.clear();
    activeKeyRef.current = activeStorageKey;

    try {
      const migratedFlag = `${currentKey}::migrated`;
      const isAuthedUserKey = activeStorageKey.startsWith(`${currentKey}::u:`);
      if (
        isAuthedUserKey &&
        localStorage.getItem(activeStorageKey) === null &&
        localStorage.getItem(migratedFlag) === null
      ) {
        const legacyRaw = localStorage.getItem(currentKey);
        if (legacyRaw !== null) {
          localStorage.setItem(activeStorageKey, legacyRaw);
          localStorage.setItem(migratedFlag, "1");
          localStorage.removeItem(currentKey);
        }
      }
    } catch {
      // Ignore storage migration errors under restricted contexts
    }

    let snapshot: string | null = null;
    const loaded = restoreScoped((key) => {
      const raw = localStorage.getItem(key);
      if (key === activeStorageKey) snapshot = raw;
      return raw;
    }, activeStorageKey);
    saved.current = snapshot;
    setStorageLocked(loaded.locked);
    setRemoteSyncNotice("");
    flagConflict(false);
    flagConflict(false);
    setDeleteWarning("");
    setSessions(loaded.sessions);
    select(loaded.activeId);
    warn(
      loaded.locked
        ? "Không đọc được lịch sử. Bản cũ được giữ nguyên, bài mới chỉ lưu trong tab."
        : "",
    );
  }, [portal, activeStorageKey]);

  useEffect(() => {
    if (portal) return;
    function changed(event: StorageEvent) {
      if (event.key !== activeStorageKey && event.key !== null) return;
      if (event.newValue === saved.current) return;
      if (event.newValue === null) {
        saved.current = null;
        const freshSess = fresh();
        setSessions([freshSess]);
        select(freshSess.id);
        flagConflict(false);
        return;
      }
      const streamingIds = new Set(requests.current.keys());
      const res = reconcileRemoteNotebook(sessions, activeId, event.newValue, streamingIds);
      if (res.conflict) {
        flagConflict(true);
      } else {
        saved.current = event.newValue;
        setSessions(res.sessions);
        select(res.activeId);
        flagConflict(false);
        setRemoteSyncNotice("Tab khác vừa cập nhật lịch sử.");
      }
    }
    window.addEventListener("storage", changed);
    return () => window.removeEventListener("storage", changed);
  }, [portal, activeStorageKey, sessions, activeId]);

  useEffect(() => {
    if (portal || storageLocked || conflict) return;
    // Reading history in a second tab must never rewrite the first tab's state.
    if (sessions === initial.sessions && activeId === initial.activeId && !retrySave) return;
    const owner = opsState?.authenticated ? opsState.user?.username : undefined;
    try {
      const existing = localStorage.getItem(activeStorageKey);
      if (existing !== saved.current) {
        flagConflict(true);
        return;
      }
      const compacted = compactSessionsForStorage(sessions);
      const serialized = serializeNotebook(compacted, activeId, owner);
      if (serialized !== saved.current) {
        try {
          localStorage.setItem(activeStorageKey, serialized);
          saved.current = serialized;
        } catch {
          // Retry with aggressive compaction (drop bulky evidence snippets on older turns)
          const tight = compactSessionsForStorage(sessions, { aggressive: true });
          const tightSerialized = serializeNotebook(tight, activeId, owner);
          localStorage.setItem(activeStorageKey, tightSerialized);
          saved.current = tightSerialized;
        }
      }
      warn("");
    } catch {
      warn("Bộ nhớ trình duyệt gần đầy hoặc bị chặn. Hãy dùng 'Sao lưu (JSON)' ở thanh bên trước khi đóng tab.");
    }
  }, [portal, activeStorageKey, sessions, activeId, retrySave, initial, storageLocked, conflict, opsState?.authenticated, opsState?.user?.username]);
  useEffect(() => () => requests.current.forEach((ctrl) => ctrl.abort()), []);

  function update(id: string, change: (s: Session) => Session) {
    setSessions((all) => all.map((s) => (s.id === id ? change(s) : s)));
  }
  function patch(fields: Partial<Session>, id = active.id) {
    update(id, (s) => ({
      ...s,
      ...fields,
      ...(fields.draft !== undefined && !s.custom && !s.turns.length
        ? { title: fields.draft.trim() ? "Nháp · " + titleFrom(fields.draft) : "Bài mới" }
        : {}),
    }));
  }
  function create(draft = "", mode = "AUTO") {
    const next = { ...fresh(draft), mode };
    setSessions((list) => [
      next,
      ...list.filter((s) => s.turns.length || s.draft || s.pinned || s.custom),
    ]);
    select(next.id);
  }
  async function openSaved(id: number | string, signal: AbortSignal, report: (message: string) => void) {
    const unavailable = () =>
      Error("Chưa tìm thấy lượt vừa gửi trong tài khoản. Hãy xem Tổng quan trước khi gửi lại.");
    const read = <T,>(get: () => Promise<T>) =>
      readHistoryWhileSaving(() => readWithReconnect(get, signal, report), signal, report);
    let recordId: number;
    let expected: string | undefined;
    if (typeof id === "string") {
      // A reload during the first turn can precede the saved URL. Only read
      // the account's own index. Never guess by title, order or another tab.
      const match = await readPendingRecord(id, () => read(() => accounts.recent(signal)), signal, report);
      if (!match) throw unavailable();
      recordId = match.id;
      expected = match.session_id;
    } else {
      recordId = id;
    }
    const data = await read(() => accounts.detail(recordId, signal));
    signal.throwIfAborted();
    if (expected && data.session_id !== expected) throw unavailable();
    const incoming = fromServer(data);
    const existing = sessions.find((s) => s.serverId === data.session_id);
    if (existing && (requests.current.has(existing.id) || deleting.current.has(existing.id)))
      throw Error("Bài này đang được cập nhật. Hãy chờ giây lát.");
    const targetId = existing?.id ?? incoming.id;
    setSessions((list) => {
      const latest = list.find((s) => s.serverId === data.session_id);
      const saved = latest ? mergeSaved(latest, incoming, data.last_turn_id) : incoming;
      return [saved, ...list.filter((s) => s.serverId !== data.session_id)];
    });
    select(targetId);
  }
  async function remove(s: Session, localOnly: boolean) {
    if (conflict) throw Error("Lịch sử đã thay đổi ở tab khác. Hãy tải lại trước khi xóa.");
    if (requests.current.has(s.id) || deleting.current.has(s.id))
      throw Error("Hãy đợi hoặc ngắt lượt đang nhận.");
    deleting.current.add(s.id);
    try {
      if (s.recordId && !localOnly) {
        await accounts.remove(s.recordId);
      } else if (s.serverId && !localOnly) {
        const result = await apiClient.clearSession(s.serverId);
        if (result.session_id !== s.serverId || result.deleted !== true)
          throw Error("Máy chủ chưa xác nhận xóa. Phiên có thể đã hết hạn.");
      }
      if (s.serverId) forgetSession(s.serverId);
      // DELETE may have yielded to another tab. Remove only the confirmed
      // session from the latest snapshot and leave other drafts untouched.
      if (!portal && !storageLocked) {
        try {
          const latest = localStorage.getItem(activeStorageKey);
          if (latest !== saved.current) {
            flagConflict(true);
            if (latest !== null) {
              const next = reconcileDeletedSession(latest, s);
              if (next !== latest) localStorage.setItem(activeStorageKey, next);
            }
          }
        } catch {
          setDeleteWarning(
            "Chưa cập nhật được bản lưu sau khi xóa. Hãy tải lại và kiểm tra lịch sử trên máy.",
          );
        }
      }
      const rest = sessions.filter((item) => item.id !== s.id);
      const next = rest[0] ?? fresh();
      setSessions((list) => (list.length === 1 ? [next] : list.filter((item) => item.id !== s.id)));
      if (s.id === active.id) select(next.id);
    } finally {
      deleting.current.delete(s.id);
    }
  }
  function changeTurn(id: string, tid: string, fields: Partial<Turn>) {
    update(id, (s) => ({
      ...s,
      turns: s.turns.map((t) => (t.id === tid ? { ...t, ...fields } : t)),
    }));
  }
  const last = active.turns[active.turns.length - 1];
  const needsCheck =
    last?.state === "failed" &&
    features.session_status === true &&
    active.serverId &&
    hasProof(active.serverId);
  // The Portal serializes chat writes per account, even in different conversations.
  const pendingSession =
    portal && features.account_history
      ? sessions.find((s) => s.turns[s.turns.length - 1]?.state === "waiting")
      : undefined;
  const cannotSend = Boolean(
    pendingSession ||
    connection !== "online" ||
    conflict ||
    last?.expired ||
    (needsCheck && blocked[last.id] !== false),
  );
  function blockTurn(tid: string, value: boolean) {
    setBlocked((prev) => ({ ...prev, [tid]: value }));
  }
  function applyReply(
    id: string,
    turn: Turn,
    recovered: NonNullable<Awaited<ReturnType<typeof readSavedReply>>>,
  ) {
    update(id, (s) => {
      const latest = s.turns[s.turns.length - 1];
      if (latest?.id !== turn.id || latest.state === "done" || s.serverId !== recovered.reply.sessionId)
        return s;
      return {
        ...s,
        draft: latest.state === "failed" && s.draft === turn.query ? "" : s.draft,
        recordId: recovered.recordId,
        expiresAt: recovered.expiresAt,
        turns: [
          ...s.turns.slice(0, -1),
          { ...recovered.reply, id: turn.id, action: turn.action, requestId: turn.requestId ?? recovered.reply.requestId },
        ],
      };
    });
  }
  async function recoverTurn(turn: Turn, confirmedId: number) {
    const { id, serverId } = active;
    if (!portal || !features.account_history || !serverId || !hasProof(serverId) ||
        last !== turn || turn.state !== "failed" || requests.current.has(id) || deleting.current.has(id))
      return false;
    const ctrl = new AbortController();
    requests.current.set(id, ctrl);
    try {
      const recovered = await readSavedReply(
        { ...active, turns: active.turns.slice(0, -1) },
        turn.query,
        AbortSignal.any([ctrl.signal, AbortSignal.timeout(15000)]),
        () => {},
        confirmedId,
        false,
        turn.requestId,
        features.request_replay === true,
      );
      if (!recovered || ctrl.signal.aborted) return false;
      applyReply(id, turn, recovered);
      return true;
    } finally {
      requests.current.delete(id);
    }
  }
  function canReplay(t?: Turn) {
    return Boolean(features.request_replay === true && t?.requestId &&
      t === last && t.state === "failed" && !t.expired &&
      !pendingSession && connection === "online" && !conflict);
  }
  async function submit(
    retry?: Turn,
    override?: {
      query: string;
      mode?: string;
      followUpMode?: import("../api/types").FollowUpMode;
      modelType?: string;
      compareModelKeys?: string[];
      clearDraft?: boolean;
    },
  ) {
    const { id, serverId, mode, action, draft } = active;
    const query = (override?.query ?? retry?.query ?? draft).trim();
    const coordinate = portal && features.reader_sync === true;
    const repeated = last?.state === "failed" && query === last.query &&
      (retry === last || (mode === last.mode && action === last.action)) ? last : undefined;
    const replay = canReplay(repeated);
    if (!query || (cannotSend && !replay) || requests.current.has(id) || deleting.current.has(id) ||
        (coordinate && studyWrites.inChat)) return;
    if (
      !replay && last?.state === "failed" &&
      query === last.query &&
      !window.confirm("Máy chủ có thể đã lưu lượt này. Gửi lại cùng câu hỏi trong phiên này?")
    )
      return;
    const ctrl = new AbortController();
    requests.current.set(id, ctrl);
    const chosenModel = override?.modelType ?? retry?.modelType;
    const turn: Turn = {
      id: localId(),
      query,
      requestId: repeated?.requestId ?? createRequestId(),
      state: "waiting",
      mode: override?.mode ?? retry?.mode ?? mode,
      action: retry?.action ?? action,
      modelType: chosenModel,
      notice: coordinate && studyWrites.writing ? "Đang lưu giáo trình trước khi gửi" : "Đang gửi đề",
      startedAt: Date.now(),
    };
    update(id, (s) => ({
      ...s,
      turns: last && (replay || (portal && localFailure(last))) && query === last.query &&
        s.turns[s.turns.length - 1]?.id === last.id
        ? [...s.turns.slice(0, -1), turn]
        : [...s.turns, turn],
      draft: (override && !override.clearDraft) ? s.draft : retry && s.draft !== query ? s.draft : "",
      action: "auto",
      title: s.turns.length || s.custom ? s.title : titleFrom(query),
    }));
    let submitted: Session | undefined;
    let started = false;
    try {
      if (coordinate) {
        await studyWrites.beginChat(ctrl.signal);
        ctrl.signal.throwIfAborted();
        if (turn.notice !== "Đang gửi đề") changeTurn(id, turn.id, {notice: "Đang gửi đề"});
      }
      const issued = serverId ? undefined : await issueSession(features.session_status === true);
      ctrl.signal.throwIfAborted();
      if (features.session_status && !serverId && !issued)
        throw Error("Không tạo được phiên an toàn. Hãy mở ứng dụng qua HTTPS rồi thử lại.");
      if (issued) patch({ serverId: issued.id }, id);
      const sid = serverId ?? issued?.id;
      if (sid && portal && features.account_history) submitted = { ...active, serverId: sid };
      const previous = submitted;
      started = true;
      if (chosenModel === "compare") {
        const cmpKeys = override?.compareModelKeys?.length ? override.compareModelKeys : ["vietlaw-7b", "vietlaw-14b"];
        const initialBranches = cmpKeys.map((k) => ({
          model_key: k,
          model_label: modelDisplayLabel(k),
        }));
        let currentProgress: import("../api/types").CompareProgress = {
          query,
          mode: turn.mode,
          branches: initialBranches,
          retrievalDone: false,
          sides: {},
          done: false,
        };
        changeTurn(id, turn.id, {
          notice: `Đang khởi chạy so sánh ${cmpKeys.length} mô hình...`,
          compareProgress: currentProgress,
        });
        try {
          const cmp = await apiClient.streamCompareModels({
            query,
            archetypeMode: turn.mode,
            sessionId: sid ?? null,
            modelKeys: cmpKeys,
            signal: ctrl.signal,
            onInit: (init) => {
              currentProgress = {
                ...currentProgress,
                mode: init.mode || currentProgress.mode,
                branches: init.branches?.length ? init.branches : currentProgress.branches,
              };
              changeTurn(id, turn.id, {
                compareProgress: currentProgress,
                notice: `Đang truy xuất căn cứ cho ${currentProgress.branches.length} mô hình...`,
              });
            },
            onRetrievalDone: (info) => {
              currentProgress = {
                ...currentProgress,
                mode: info.mode || currentProgress.mode,
                retrievalDone: true,
                evidenceCount: info.evidence_count,
              };
              changeTurn(id, turn.id, {
                compareProgress: currentProgress,
                notice: `Đã truy xuất căn cứ · Đang chờ ${currentProgress.branches.length} mô hình phân tích...`,
              });
            },
            onBranchDone: (side) => {
              currentProgress = {
                ...currentProgress,
                sides: {
                  ...currentProgress.sides,
                  [side.model_key]: side,
                },
              };
              const finishedCount = Object.keys(currentProgress.sides).length;
              const totalCount = currentProgress.branches.length;
              changeTurn(id, turn.id, {
                compareProgress: currentProgress,
                notice: `Đã xong ${finishedCount}/${totalCount} mô hình...`,
              });
            },
          });
          changeTurn(id, turn.id, {
            state: "done",
            notice: undefined,
            modelType: "compare",
            compareResult: cmp,
            compareProgress: undefined,
            answer: cmp.results?.[0]?.answer ?? cmp.right_14b.answer,
          });
          if (typeof window !== "undefined") {
            window.dispatchEvent(new Event("vietlaw:ops-refresh"));
          }
          return;
        } catch (cmpErr) {
          changeTurn(id, turn.id, { compareProgress: undefined });
          if (typeof window !== "undefined") {
            window.dispatchEvent(new Event("vietlaw:ops-refresh"));
          }
          throw cmpErr;
        }
      }
      let deltaBuf = "";
      let flushTimer: ReturnType<typeof setTimeout> | undefined;
      let streamedText = "";
      const flushDeltas = () => {
        if (flushTimer !== undefined) {
          clearTimeout(flushTimer);
          flushTimer = undefined;
        }
        if (!deltaBuf) return;
        streamedText += deltaBuf;
        deltaBuf = "";
        changeTurn(id, turn.id, { answer: streamedText, notice: "Đang soạn lời giải..." });
      };

      let result;
      try {
        result = await withSavedReply(
          ctrl.signal,
          (signal) =>
            apiClient.streamChat({
              query,
              requestId: turn.requestId,
              sessionId: sid ?? null,
              messages: priorHistory(active),
              modelType: chosenModel,
              archetypeMode: turn.mode,
              inheritanceCaseAction: features.inheritance_follow_up === false ? "auto" : turn.action,
              followUpMode: override?.followUpMode ?? "none",
              signal,
              onSession: (serverId) => patch({ serverId }, id),
              onStage: (notice) => changeTurn(id, turn.id, { notice }),
              onProgress: ({ stage, message }) => changeTurn(id, turn.id, { stage, notice: message }),
              onDelta: (chunk) => {
                deltaBuf += chunk;
                if (flushTimer === undefined) {
                  flushTimer = setTimeout(flushDeltas, 45);
                }
              },
            }),
          previous && (previous.recordId || hasProof(previous.serverId!))
            ? (signal) => readSavedReply(
                previous, query, signal, () => {}, undefined, true, turn.requestId,
                features.request_replay === true,
              )
            : undefined,
        );
      } finally {
        flushDeltas();
      }
      ctrl.signal.throwIfAborted();
      if ("saved" in result) {
        applyReply(id, turn, result.saved);
        return;
      }
      const done = finishTurn(turn, result.live);
      if (features.account_history && done.state === "done") {
        void accounts
          .recent()
          .then((items) => {
            const row = items.find((v) => v.session_id === result.live.sessionId);
            if (row) patch({ recordId: row.id, expiresAt: row.expires_at }, id);
          })
          .catch(() => {
            /* The saved list remains available on Overview. */
          });
      }
      changeTurn(id, turn.id, done);
      if (typeof window !== "undefined") {
        window.dispatchEvent(new Event("vietlaw:ops-refresh"));
      }
      if (done.state === "failed") update(id, (s) => ({ ...s, draft: s.draft || query }));
    } catch (e) {
      const error = e as ApiError;
      if (error?.status === 401 && error?.code === "auth_required" && typeof window !== "undefined") {
        window.dispatchEvent(new Event("vietlaw:auth-required"));
      }
      const expired = ([401, 404, 410].includes(error?.status ?? 0) && error?.code !== "auth_required")
        || error?.code === "request_id_conflict" || error?.code === "request_interrupted";
      if (submitted && !ctrl.signal.aborted && (!(e as ApiError)?.status || gatewayError(e))) {
        changeTurn(id, turn.id, { notice: "Đang tìm lại phản hồi đã lưu" });
        try {
          // Allow the server's queue and model to finish within the original
          // turn's time window, even when the response socket closed early.
          const remaining = Math.max(6500, 125000 - (Date.now() - turn.startedAt!));
          const recovered = await readSavedReply(
            submitted,
            query,
            AbortSignal.any([ctrl.signal, AbortSignal.timeout(remaining)]),
            (notice) => changeTurn(id, turn.id, { notice }),
            undefined,
            false,
            turn.requestId,
            features.request_replay === true,
          );
          if (recovered && !ctrl.signal.aborted) {
            applyReply(id, turn, recovered);
            return;
          }
        } catch {
          // Preserve the original notice and the draft. Never resubmit a POST.
        }
      }
      const notice = ctrl.signal.aborted
        ? started ? "Đã ngắt nhận trên trình duyệt. Máy chủ có thể vẫn xử lý." : "Đã hủy trước khi gửi. Đề vẫn còn trong ô nhập."
        : describeError(e);
      changeTurn(id, turn.id, { state: "failed", expired, notice });
      update(id, (s) => ({ ...s, draft: s.draft || query }));
    } finally {
      requests.current.delete(id);
      if (coordinate) studyWrites.endChat();
    }
  }
  async function rate(t: Turn, rating: 1 | -1, note?: string, share = false) {
    if (features.feedback !== true || t.rating || feedback.current.has(t.id)) return;
    feedback.current.add(t.id);
    try {
      if (features.account_history) {
        if (!t.sessionId || !t.telemetry?.turn_id || !t.answer)
          throw Error("Chưa có mã lượt đã lưu.");
        await accounts.report(
          t.sessionId,
          t.telemetry.turn_id,
          t.query,
          t.answer,
          note || (rating === 1 ? "Hữu ích" : "Cần xem lại"),
          share,
        );
        changeTurn(active.id, t.id, { rating });
        return;
      }
      const result = await apiClient.submitFeedback({
        query: t.query,
        rating,
        session_id: t.sessionId,
        turn_id: t.telemetry?.turn_id,
        mode: t.telemetry?.mode ?? t.provenance?.mode ?? t.mode,
        correction_note: note || undefined,
      });
      if (result.status !== "recorded") throw Error("Chưa xác nhận phản hồi.");
      changeTurn(active.id, t.id, { rating });
    } finally {
      feedback.current.delete(t.id);
    }
  }
  function download() {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(
      new Blob([JSON.stringify(active, null, 2)], { type: "application/json" }),
    );
    link.download = "VietLaw-" + new Date().toISOString().slice(0, 10) + ".json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }
  function exportAllHistory() {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(
      new Blob([exportAllHistoryJson(sessions)], { type: "application/json" }),
    );
    const uname = opsState?.authenticated && opsState.user?.username ? opsState.user.username : "guest";
    link.download = `VietLaw-LichSu-${uname}-${new Date().toISOString().slice(0, 10)}.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }
  function importHistory(rawJson: string): number {
    const imported = importHistoryJson(rawJson);
    setSessions((prev) => {
      const kept = prev.filter((s) => s.custom || s.pinned || s.draft || s.turns.length);
      return [...imported, ...kept];
    });
    if (imported[0]) select(imported[0].id);
    return imported.length;
  }
  function clearLocalHistory() {
    const next = fresh();
    try {
      localStorage.removeItem(activeStorageKey);
      saved.current = null;
    } catch {
      // Ignore storage errors
    }
    flagConflict(false);
    setSessions([next]);
    select(next.id);
  }
  function reloadFromStorage() {
    let snapshot: string | null = null;
    const loaded = restoreScoped((key) => {
      const raw = localStorage.getItem(key);
      if (key === activeStorageKey) snapshot = raw;
      return raw;
    }, activeStorageKey);
    saved.current = snapshot;
    setStorageLocked(loaded.locked);
    setRemoteSyncNotice("");
    flagConflict(false);
    flagConflict(false);
    setSessions(loaded.sessions);
    select(loaded.activeId);
    warn("");
  }

  const meaningfulCount = sessions.filter((s) => s.custom || s.pinned || s.draft || s.turns.length).length;
  const approxKB = Math.max(1, Math.round((saved.current?.length ?? 0) / 1024));
  const maxSessions = opsState?.authenticated ? (opsState.user?.plan_capabilities?.max_sessions ?? null) : null;
  const scopeLabel = portal
    ? "Bài trong tab"
    : opsState?.ops_enabled
      ? opsState.authenticated && opsState.user?.username
        ? `Lịch sử máy (${opsState.user.username})`
        : "Lịch sử máy (khách)"
      : "Lịch sử trên máy";

  return {
    active,
    features,
    profile,
    portal,
    openSaved,
    connection,
    retryConnection: () => reload((n) => n + 1),
    sessions,
    select,
    create,
    remove,
    patch,
    submit,
    submitFollowUp: (query: string, mode?: string, followUpMode: import("../api/types").FollowUpMode = "why_true_false") =>
      submit(undefined, { query, mode, followUpMode }),
    rate,
    download,
    exportAllHistory,
    importHistory,
    clearLocalHistory,
    reloadFromStorage,
    remoteSyncNotice,
    clearRemoteSyncNotice: () => setRemoteSyncNotice(""),
    storageInfo: {
      sessionCount: meaningfulCount,
      maxSessions,
      approxKB,
      scopeLabel,
    },
    cannotSend,
    canReplay,
    pendingSession,
    studyWrites,
    blockTurn,
    recoverTurn,
    warning:
      deleteWarning ||
      (conflict
        ? "Lịch sử đã thay đổi ở tab khác. Tab này tạm dừng lưu và gửi. Hãy xuất bản nháp hoặc tải lại."
        : warning),
    retrySave: conflict || storageLocked ? undefined : () => save((n) => n + 1),
    stop: () => requests.current.get(active.id)?.abort(),
  };
}
const Context = createContext<ReturnType<typeof useNotebook> | null>(null);
export function WorkspaceSessionProvider({ children }: { children: ReactNode }) {
  const value = useNotebook();
  return <Context.Provider value={value}>{children}</Context.Provider>;
}
export function useWorkspaceSessions() {
  return useContext(Context)!;
}
