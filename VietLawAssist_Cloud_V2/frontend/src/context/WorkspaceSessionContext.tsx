import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { apiClient } from "@/api/client";
import type { ChatMessage } from "@/api/types";
import {
  cleanLeakedArtifacts,
  createInitialSession,
  loadSavedSessions,
  STORAGE_KEY,
  type WorkspaceSession,
} from "@/views/reasoning/constants";

export interface WorkspaceSessionContextValue {
  sessions: WorkspaceSession[];
  activeSession: WorkspaceSession;
  activeSessionId: string;
  setActiveSessionId: (id: string) => void;
  inputQuery: string;
  setInputQuery: (q: string) => void;
  archetypeMode: string;
  setArchetypeMode: (mode: string) => void;
  isStreaming: boolean;
  selectedMessageId: string | null;
  setSelectedMessageId: (id: string | null) => void;
  createSession: () => void;
  renameSession: (id: string, title: string) => void;
  togglePinSession: (id: string) => void;
  deleteSession: (id: string) => Promise<void>;
  exportSession: (activeModel: string) => void;
  submitQuery: (overrideQuery?: string, activeModel?: string, onTelemetryDone?: (t: any) => void) => Promise<void>;
  submitMessageFeedback: (msgId: string, query: string, mode: string, rating: 1 | -1, note?: string) => Promise<void>;
  stopStream: () => void;
}

const WorkspaceSessionContext = createContext<WorkspaceSessionContextValue | null>(null);

export function WorkspaceSessionProvider({ children }: { children: React.ReactNode }) {
  const [initialSessions] = useState<WorkspaceSession[]>(loadSavedSessions);
  const [sessions, setSessions] = useState<WorkspaceSession[]>(initialSessions);
  const [activeSessionId, setActiveSessionId] = useState<string>(() => initialSessions[0].id);
  const [inputQuery, setInputQuery] = useState("");
  const [archetypeMode, setArchetypeMode] = useState("AUTO");
  const [isStreaming, setIsStreaming] = useState(false);
  const [selectedMessageId, setSelectedMessageId] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const storageTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const activeSession =
    sessions.find((s) => s.id === activeSessionId) || sessions[0] || createInitialSession(1);

  useEffect(() => {
    if (isStreaming) return;
    if (storageTimerRef.current) clearTimeout(storageTimerRef.current);
    storageTimerRef.current = setTimeout(() => {
      try {
        const pinned = sessions.filter((s) => s.pinned);
        const unpinned = sessions.filter((s) => !s.pinned);
        const ordered = [...pinned, ...unpinned];
        const clean = ordered.slice(0, 15).map((s) => ({
          ...s,
          messages: s.messages.slice(-24).map((m) => ({ ...m, isStreaming: false })),
        }));
        localStorage.setItem(STORAGE_KEY, JSON.stringify(clean));
      } catch (_e) {
        // ignore storage quota errors
      }
    }, 400);
    return () => {
      if (storageTimerRef.current) clearTimeout(storageTimerRef.current);
    };
  }, [sessions, isStreaming]);

  const updateSessionMessages = useCallback(
    (sessionId: string, updater: (msgs: ChatMessage[]) => ChatMessage[]) => {
      setSessions((prev) =>
        prev.map((s) => {
          if (s.id !== sessionId) return s;
          const nextMsgs = updater(s.messages);
          const firstUser = nextMsgs.find((m) => m.role === "user");
          const nextTitle =
            !s.isCustomTitle && firstUser
              ? (firstUser.content || "").slice(0, 42) +
                ((firstUser.content || "").length > 42 ? "..." : "")
              : s.title;
          return { ...s, title: nextTitle, messages: nextMsgs };
        })
      );
    },
    []
  );

  const createSession = useCallback(() => {
    if (isStreaming) return;
    const next = createInitialSession(sessions.length + 1);
    setSessions((prev) => {
      const pinned = prev.filter((s) => s.pinned);
      const unpinned = prev.filter((s) => !s.pinned);
      return [...pinned, next, ...unpinned];
    });
    setActiveSessionId(next.id);
    setSelectedMessageId(null);
  }, [isStreaming, sessions.length]);

  const renameSession = useCallback((sessionId: string, title: string) => {
    const trimmed = title.trim();
    if (!trimmed) return;
    setSessions((prev) =>
      prev.map((s) =>
        s.id === sessionId ? { ...s, title: trimmed, isCustomTitle: true } : s
      )
    );
  }, []);

  const togglePinSession = useCallback((sessionId: string) => {
    setSessions((prev) => {
      const toggled = prev.map((s) =>
        s.id === sessionId ? { ...s, pinned: !s.pinned } : s
      );
      const pinned = toggled.filter((s) => s.pinned);
      const unpinned = toggled.filter((s) => !s.pinned);
      return [...pinned, ...unpinned];
    });
  }, []);

  const deleteSession = useCallback(
    async (sessionId: string) => {
      if (isStreaming) return;
      try {
        await apiClient.clearSession(sessionId);
      } catch (_e) {
        // non-fatal
      }
      setSessions((prev) => {
        const remaining = prev.filter((s) => s.id !== sessionId);
        if (remaining.length === 0) {
          const fresh = createInitialSession(1);
          setActiveSessionId(fresh.id);
          setSelectedMessageId(null);
          return [fresh];
        }
        if (activeSessionId === sessionId) {
          setActiveSessionId(remaining[0].id);
          setSelectedMessageId(null);
        }
        return remaining;
      });
    },
    [activeSessionId, isStreaming]
  );

  const exportSession = useCallback(
    (activeModel: string) => {
      const payload = {
        exported_at: new Date().toISOString(),
        session_id: activeSession.id,
        title: activeSession.title,
        pinned: Boolean(activeSession.pinned),
        active_model: activeModel,
        turns: activeSession.messages.filter((m) => m.id !== "welcome"),
      };
      const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `vietlaw_session_${activeSession.id}.json`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    },
    [activeSession]
  );

  const stopStream = useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
  }, []);

  const submitQuery = useCallback(
    async (
      overrideQuery?: string,
      activeModel = "cloud-v2",
      onTelemetryDone?: (t: any) => void
    ) => {
      const queryText = (overrideQuery !== undefined ? overrideQuery : inputQuery).trim();
      if (!queryText || isStreaming) return;

      const targetSessionId = activeSession.id;
      const priorHistory = activeSession.messages
        .filter((m) => m.id !== "welcome" && (m.role === "user" || m.role === "assistant"))
        .slice(-8)
        .map((m) => ({
          role: m.role,
          content: m.role === "user" ? m.content || "" : m.answer || "",
        }));

      const userMsg: ChatMessage = {
        id: `usr_${Date.now()}`,
        role: "user",
        content: queryText,
        timestamp: new Date().toLocaleTimeString("vi-VN"),
      };

      const aiMsgId = `ast_${Date.now() + 1}`;
      const aiMsg: ChatMessage = {
        id: aiMsgId,
        role: "assistant",
        think: "",
        answer: "",
        provenance: null,
        telemetry: null,
        isStreaming: true,
        activeStageIndex: 0,
        timestamp: new Date().toLocaleTimeString("vi-VN"),
      };

      updateSessionMessages(targetSessionId, (msgs) => [...msgs, userMsg, aiMsg]);
      setSelectedMessageId(aiMsgId);
      setInputQuery("");
      setIsStreaming(true);

      const controller = new AbortController();
      abortRef.current = controller;
      let thinkAcc = "";
      let answerAcc = "";
      let flushTimer: ReturnType<typeof setTimeout> | null = null;

      const flushAccumulators = () => {
        if (flushTimer) {
          clearTimeout(flushTimer);
          flushTimer = null;
        }
        const nextThink = thinkAcc;
        const nextAnswer = cleanLeakedArtifacts(answerAcc);
        updateSessionMessages(targetSessionId, (msgs) =>
          msgs.map((m) =>
            m.id === aiMsgId
              ? { ...m, think: nextThink, answer: nextAnswer, activeStageIndex: 3 }
              : m
          )
        );
      };

      const scheduleFlush = () => {
        if (flushTimer) return;
        flushTimer = setTimeout(flushAccumulators, 70);
      };

      try {
        await apiClient.streamChat({
          query: queryText,
          sessionId: targetSessionId,
          messages: priorHistory,
          modelType: activeModel || "cloud-v2",
          archetypeMode: archetypeMode || "AUTO",
          signal: controller.signal,
          onProvenance: (prov) => {
            updateSessionMessages(targetSessionId, (msgs) =>
              msgs.map((m) =>
                m.id === aiMsgId ? { ...m, provenance: prov, activeStageIndex: 2 } : m
              )
            );
          },
          onSymbolicAnchor: (anchor) => {
            updateSessionMessages(targetSessionId, (msgs) =>
              msgs.map((m) =>
                m.id === aiMsgId ? { ...m, symbolicAnchor: anchor, activeStageIndex: 3 } : m
              )
            );
          },
          onReset: () => {
            if (flushTimer) {
              clearTimeout(flushTimer);
              flushTimer = null;
            }
            thinkAcc = "";
            answerAcc = "";
            updateSessionMessages(targetSessionId, (msgs) =>
              msgs.map((m) => (m.id === aiMsgId ? { ...m, think: "", answer: "" } : m))
            );
          },
          onThink: (delta) => {
            thinkAcc += delta;
            scheduleFlush();
          },
          onAnswer: (delta) => {
            answerAcc += delta;
            scheduleFlush();
          },
          onAnswerReplace: (corrected) => {
            if (flushTimer) {
              clearTimeout(flushTimer);
              flushTimer = null;
            }
            answerAcc = cleanLeakedArtifacts(corrected);
            updateSessionMessages(targetSessionId, (msgs) =>
              msgs.map((m) =>
                m.id === aiMsgId ? { ...m, answer: answerAcc, activeStageIndex: 4 } : m
              )
            );
          },
          onError: (streamErr) => {
            updateSessionMessages(targetSessionId, (msgs) =>
              msgs.map((m) => (m.id === aiMsgId ? { ...m, streamError: streamErr } : m))
            );
          },
          onTelemetry: (telem) => {
            flushAccumulators();
            updateSessionMessages(targetSessionId, (msgs) =>
              msgs.map((m) =>
                m.id === aiMsgId
                  ? {
                      ...m,
                      telemetry: telem,
                      provenance: telem?.provenance || m.provenance,
                      activeStageIndex: 5,
                    }
                  : m
              )
            );
            if (onTelemetryDone) onTelemetryDone(telem);
          },
        });
        flushAccumulators();
      } catch (err: any) {
        if (controller.signal.aborted || err?.name === "AbortError") {
          updateSessionMessages(targetSessionId, (msgs) =>
            msgs.map((m) =>
              m.id === aiMsgId
                ? { ...m, answer: m.answer || "Đã dừng sinh văn bản theo yêu cầu.", isStreaming: false }
                : m
            )
          );
        } else {
          updateSessionMessages(targetSessionId, (msgs) =>
            msgs.map((m) =>
              m.id === aiMsgId
                ? {
                    ...m,
                    streamError: {
                      code: "CONNECTION_ERROR",
                      message: err?.message || "Không thể kết nối Backend FastAPI V2.",
                      retryable: true,
                    },
                    isStreaming: false,
                  }
                : m
            )
          );
        }
      } finally {
        abortRef.current = null;
        setIsStreaming(false);
        updateSessionMessages(targetSessionId, (msgs) =>
          msgs.map((m) => (m.id === aiMsgId ? { ...m, isStreaming: false } : m))
        );
      }
    },
    [activeSession, archetypeMode, inputQuery, isStreaming, updateSessionMessages]
  );

  const submitMessageFeedback = useCallback(
    async (msgId: string, query: string, mode: string, rating: 1 | -1, note?: string) => {
      const targetSessionId = activeSession.id;
      const targetMsg = activeSession.messages.find((m) => m.id === msgId);
      const turnId = typeof targetMsg?.telemetry?.turn_id === "number" ? targetMsg.telemetry.turn_id : null;
      await apiClient.submitFeedback({
        session_id: targetSessionId,
        turn_id: turnId,
        query: query || "(Truy vấn không rõ)",
        mode: mode || "AUTO",
        rating,
        error_category: rating === -1 ? "user_flagged" : undefined,
        correction_note: note,
      });
      updateSessionMessages(targetSessionId, (msgs) =>
        msgs.map((m) => (m.id === msgId ? { ...m, feedbackSubmitted: rating } : m))
      );
    },
    [activeSession, updateSessionMessages]
  );

  return (
    <WorkspaceSessionContext.Provider
      value={{
        sessions,
        activeSession,
        activeSessionId,
        setActiveSessionId,
        inputQuery,
        setInputQuery,
        archetypeMode,
        setArchetypeMode,
        isStreaming,
        selectedMessageId,
        setSelectedMessageId,
        createSession,
        renameSession,
        togglePinSession,
        deleteSession,
        exportSession,
        submitQuery,
        submitMessageFeedback,
        stopStream,
      }}
    >
      {children}
    </WorkspaceSessionContext.Provider>
  );
}

export function useWorkspaceSessions(): WorkspaceSessionContextValue {
  const ctx = useContext(WorkspaceSessionContext);
  if (!ctx) {
    throw new Error("useWorkspaceSessions must be used within WorkspaceSessionProvider");
  }
  return ctx;
}
