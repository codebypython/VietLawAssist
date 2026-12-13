import { requestJson } from "./client.ts";
import { readProgress, type Progress } from "../context/study.ts";

type RecordState = {edition: string; revision: number; progress: Progress | null};
const invalid = () => new Error("Không xác nhận được bản lưu giáo trình. Hãy thử tải lại.");
const validKey = (ids: Set<string>, key: unknown): key is string =>
  typeof key === "string" && ids.has(key);

export function parseRecord(raw: unknown, edition: string, ids: Set<string>): RecordState {
  const r = raw as RecordState;
  if (!r || r.edition !== edition || !Number.isSafeInteger(r.revision) || r.revision < 0) throw invalid();
  const p = r.progress;
  if (p === null) return { edition, revision: r.revision, progress: null };
  if (!p || !validKey(ids,p.id) || !Number.isInteger(p.pdf) || p.pdf < 1 || p.pdf > 298 ||
      !Array.isArray(p.marks) || new Set(p.marks).size !== p.marks.length ||
      !p.marks.every(key => validKey(ids,key)) || !p.notes || Array.isArray(p.notes) ||
      typeof p.notes !== "object" || !Object.entries(p.notes).every(([key,note]) =>
        validKey(ids,key) && typeof note === "string" && note.length <= 4000)) throw invalid();
  // Serialize only the fields in the contract, even if callers hold PDF objects.
  const {id,pdf,marks,notes} = p;
  return { edition, revision: r.revision, progress: {id,pdf,marks,notes} };
}

function equal(a: Progress, b: Progress) {
  return a.id === b.id && a.pdf === b.pdf && a.marks.length === b.marks.length &&
    a.marks.every(k=>b.marks.includes(k)) &&
    Object.keys(a.notes).length === Object.keys(b.notes).length &&
    Object.entries(a.notes).every(([k,v])=>b.notes[k]===v);
}

export function readerApi(edition: string, session: string, ids: Set<string>) {
  async function send(body?: string, signal?: AbortSignal) {
    if (!session) throw invalid();
    const bytes = body && new TextEncoder().encode(body).byteLength;
    if (bytes && bytes > 128 * 1024) throw Object.assign(invalid(),{status:413});
    const data = await requestJson("/api/v1/reader", {
      method: body ? "PUT" : "GET", mode:"same-origin", redirect:"error", credentials:"same-origin",
      cache:"no-store", signal, body, keepalive: !!bytes && bytes < 60000,
      headers: {"X-Reader-Session":session},
    }, headers => {
      if (headers.get("X-Reader-Session") !== session) throw Object.assign(invalid(),{status:403});
    });
    return parseRecord(data,edition,ids);
  }
  return {
    read: (signal?: AbortSignal) => send(undefined,signal),
    async write(revision: number, progress: Progress) {
      const data = parseRecord({edition,revision,progress},edition,ids);
      const result = await send(JSON.stringify(data));
      if (result.revision !== revision+1 || !result.progress || !equal(progress,result.progress))
        throw invalid();
      return result;
    },
  };
}

// Merge per lesson against the last confirmed snapshot. A deleted book or
// two different edits to one note need the reader's attention.
export function reconcile(base: Progress|null, local: Progress, remote: Progress|null): Progress|null {
  if (!remote) return null;
  const old = base ?? readProgress(null);
  const notes = {...remote.notes};
  const marks = new Set(remote.marks);
  for (const key of new Set([...Object.keys(old.notes),...Object.keys(local.notes)])) {
    if (old.notes[key] === local.notes[key]) continue;
    if (old.notes[key] !== remote.notes[key] && local.notes[key] !== remote.notes[key]) return null;
    if (local.notes[key] === undefined) delete notes[key];
    else notes[key] = local.notes[key];
  }
  for (const key of old.marks) if (!local.marks.includes(key)) marks.delete(key);
  for (const key of local.marks) if (!old.marks.includes(key)) marks.add(key);
  return {id:local.id,pdf:local.pdf,notes,marks:[...marks]};
}

type Transport = ReturnType<typeof readerApi>;
type Issue = "" | "conflict" | "busy" | "session" | "large" | "failed";
export class ReaderQueue {
  private base: RecordState;
  private api: Pick<Transport,"write"> & Partial<Pick<Transport,"read">>;
  private notify: () => void;
  private flight?: Promise<boolean>;
  value: Progress;
  dirty = false;
  issue: Issue = "";

  constructor(base: RecordState, api: ReaderQueue["api"], notify: () => void) {
    this.base = base;
    this.api = api;
    this.notify = notify;
    this.value = base.progress ?? readProgress(null);
  }
  change(next: Progress) {
    this.value = next;
    this.dirty = true;
    if (this.issue !== "session" && this.issue !== "conflict") this.issue = "";
    this.notify();
  }
  flush(): Promise<boolean> {
    if (this.flight) return this.flight;
    if (!this.dirty) return Promise.resolve(true);
    if (this.issue === "session" || this.issue === "conflict") return Promise.resolve(false);
    this.issue = "";
    this.flight = this.commit().catch(error => {
      const status = error?.status;
      this.issue = status===401 || status===403 ? "session" :
        status===413 ? "large" : status===409 ? "busy" : "failed";
      return false;
    }).finally(()=>{this.flight=undefined;this.notify()});
    return this.flight;
  }
  private async commit() {
    let retries = 0;
    while (this.dirty) {
      const submitted = this.value;
      try {
        this.base = await this.api.write(this.base.revision,submitted);
        this.dirty = this.value !== submitted;
        retries = 0;
      } catch (error) {
        const status = (error as {status?:number})?.status;
        if ((status!==409 && status!==503) || !this.api.read || retries++>=2) throw error;
        const latest = await this.api.read();
        if (latest.revision < this.base.revision) throw invalid();
        if (latest.revision === this.base.revision) {
          if (status===503) throw error;
          await new Promise(ok=>setTimeout(ok,250*retries));
          continue;
        }
        // A response can be lost after the write has committed.
        if (latest.progress && equal(submitted,latest.progress)) {
          this.base=latest;
          this.dirty = this.value !== submitted;
          continue;
        }
        const merged = reconcile(this.base.progress,this.value,latest.progress);
        if (!merged) {
          this.issue="conflict";
          return false;
        }
        this.value=merged;
        this.base=latest;
        this.notify();
      }
    }
    return true;
  }
}
