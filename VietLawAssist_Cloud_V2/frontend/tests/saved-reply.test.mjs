import { test } from "node:test";
import assert from "node:assert/strict";
import { savedReply, mergeSaved } from "../src/context/history.ts";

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

test("an unsaved failed attempt does not hide its only saved retry", () => {
  const unsent = { id: "lost", state: "failed", query: "Đề" };
  const previous = { ...current, turns: [old, unsent] };
  assert.equal(savedReply(stored, previous, "Đề", 4), newer);
  const failed = { ...previous, turns: [...previous.turns, { ...unsent, id: "retry" }] };
  assert.equal(mergeSaved(failed, stored, 4).turns.at(-1), newer);
  assert.equal(mergeSaved(failed, stored, 4).draft, "");
  assert.equal(mergeSaved({ ...failed, draft: "Nháp" }, stored, 4).draft, "Nháp");
  assert.equal(mergeSaved(failed, current, 2), failed);
  assert.equal(savedReply({ ...stored, turns: [old, newer, newer] }, previous, "Đề", 4), undefined);
  assert.equal(savedReply(stored, previous, "Đề khác", 4), undefined);
  assert.equal(savedReply(stored, {...current, turns: [old, {...unsent, state: "waiting"}]}, "Đề", 4), undefined);
  const savedError = { ...unsent, telemetry: { turn_id: 3, outcome: "error" } };
  const withError = { ...current, turns: [old, savedError] };
  assert.equal(savedReply(stored, withError, "Đề", 4), undefined);
  assert.equal(savedReply({ ...stored, turns: [old, savedError, newer] }, withError, "Đề", 4), newer);
});
