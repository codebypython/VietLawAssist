import { test } from "node:test";
import assert from "node:assert/strict";
import { savedReply } from "../src/context/history.ts";

const old = { id: "first", state: "done", query: "Đề", answer: "Trước", telemetry: { turn_id: 2 } };
const newer = {
  id: "server",
  state: "done",
  query: "Đề",
  answer: "Sau",
  telemetry: { turn_id: 4, outcome: "answer" },
};
const stored = { serverId: "abc", recordId: 11, turns: [old, newer] };
const current = { serverId: "abc", recordId: 11, turns: [old], draft: "Đề" };

test("only accept a new, completed reply to the exact pending question", () => {
  assert.equal(savedReply(stored, current, "Đề", 4), newer);
  for (const changed of [
    { query: "Khác" },
    { state: "failed" },
    { answer: "  " },
    { telemetry: { turn_id: 2 } },
    { telemetry: { turn_id: 4, outcome: "error" } },
    { telemetry: { turn_id: 4, outcome: "truncated" } },
    { telemetry: { turn_id: 4, outcome: "empty" } },
    { telemetry: {} },
  ])
    assert.equal(
      savedReply({ ...stored, turns: [old, { ...newer, ...changed }] }, current, "Đề", 4),
      undefined,
    );
  assert.equal(savedReply({ ...stored, serverId: "def" }, current, "Đề", 4), undefined);
  assert.equal(savedReply({ ...stored, recordId: 7 }, current, "Đề", 4), undefined);
  assert.equal(savedReply(stored, current, "Đề", 6), undefined);
  assert.equal(savedReply({ ...stored, turns: [old] }, current, "Đề", 2), undefined);
  assert.equal(savedReply({ ...stored, turns: [newer] }, current, "Đề", 4), undefined);
  assert.equal(savedReply({ ...stored, turns: [old, old, newer] }, current, "Đề", 4), undefined);
});
