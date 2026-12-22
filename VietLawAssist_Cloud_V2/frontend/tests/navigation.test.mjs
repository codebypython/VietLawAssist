import { test } from "node:test";
import assert from "node:assert/strict";
import { firstTurnHint, sessionHint, findAccountRecord, readPendingRecord } from "../src/context/navigation.ts";

const record = { session_id: "sess_" + "ab".repeat(32), id: 4 };
const other = { session_id: "sess_" + "cd".repeat(32), id: 9 };

test("pending lookup rejects collisions, checks full IDs and stops when aborted", async () => {
  const ctrl = new AbortController();
  const hint = sessionHint(record.session_id);
  const rows = [record, { ...other, session_id: "sess_" + "1".repeat(32) + hint }];
  const noRetry = () => assert.fail("not missing");
  assert.equal(await readPendingRecord(hint, async () => rows, ctrl.signal, noRetry), undefined);
  assert.equal(await readPendingRecord(record.session_id, async () => rows, ctrl.signal, noRetry), record);
  let reads = 0;
  await assert.rejects(readPendingRecord(hint, async () => {
    reads++;
    return [other];
  }, ctrl.signal, () => ctrl.abort()), { name: "AbortError" });
  assert.equal(reads, 1);
});

test("a navigation hint is opaque and only valid for generated Portal session IDs", () => {
  const pendingVietLaw = sessionHint(record.session_id);
  assert.equal(pendingVietLaw.length, 32);
  assert.equal(firstTurnHint({pendingVietLaw}), pendingVietLaw);
  for (const value of [null,undefined,"","some text","a".repeat(31),record.session_id,42,["a".repeat(32)]]) {
    assert.equal(firstTurnHint({pendingVietLaw:value}), undefined);
  }
  assert.equal(firstTurnHint(null), undefined);
  assert.equal(sessionHint("arbitrary-session"), undefined);
});

test("only a unique account match can resume a first reply, never the most recent by default", () => {
  const hint = sessionHint(record.session_id);
  assert.equal(findAccountRecord(hint, [other,record]),record);
  assert.equal(findAccountRecord(hint,[other]),undefined);
  assert.equal(findAccountRecord(hint,[{...record,id:-1}]),undefined);
  assert.equal(findAccountRecord(hint,[record,{id:5,session_id:"sess_"+"1".repeat(32)+hint}]),undefined);
});
