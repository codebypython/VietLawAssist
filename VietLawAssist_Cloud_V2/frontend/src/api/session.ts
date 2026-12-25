import { requestJson } from "./client.ts";

// Proofs live in memory only. A reload deliberately drops access to status.
const keys = new Map<string, string>();
const hex = (bytes: Uint8Array) =>
  Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
export async function issueSession(enabled: boolean, trusted = globalThis.isSecureContext) {
  if (!enabled || !trusted || !globalThis.crypto?.subtle) return;
  const key = hex(crypto.getRandomValues(new Uint8Array(32)));
  const hash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(key));
  const id = "sess_" + hex(new Uint8Array(hash));
  keys.set(id, key);
  return { id };
}
export function forgetSession(id: string) {
  keys.delete(id);
}
export function hasProof(id: string) {
  return keys.has(id);
}
export function getSessionKey(id: string): string | undefined {
  return keys.get(id);
}
export async function checkSession(id: string, signal?: AbortSignal) {
  const key = keys.get(id);
  if (!key) return;
  return requestJson<{
    exists: boolean;
    pending: boolean;
    state: string;
    last_turn_id: number | null;
  }>("/api/v1/chat/session/" + id + "/status", {
    signal,
    headers: { "X-VietLaw-Session-Key": key },
    redirect: "error",
    cache: "no-store",
    mode: "same-origin",
  });
}
