import { test } from "node:test";
import assert from "node:assert/strict";
import { mergeSaved } from "../src/context/history.ts";

function snapshot(...ids) {
  return {
    id: "snapshot",
    serverId: "same",
    draft: "",
    title: "Saved",
    recordId: 7,
    turns: ids.map((turn_id) => ({ state: "done", telemetry: { turn_id } })),
  };
}

test("a delayed history response cannot erase a finished answer or a new draft", () => {
  const latest = { ...snapshot(2, 4), draft: "Tiếp theo", id: "local" };
  assert.equal(mergeSaved(latest, snapshot(2), 2), latest);
  assert.equal(mergeSaved(latest, snapshot(2, 3)), latest);
  assert.equal(mergeSaved(latest, snapshot(2)), latest);
  const waiting = { ...latest, turns: [...latest.turns, { state: "waiting" }] };
  assert.equal(mergeSaved(waiting, snapshot(2, 4), 4), waiting);
  const restored = mergeSaved(latest, snapshot(2, 4, 6), 6);
  assert.equal(restored.turns.length, 3);
  assert.equal(restored.draft, "Tiếp theo");
  assert.equal(restored.id, "local");
});

test("an incomplete local response can recover from a full server snapshot", () => {
  const latest = snapshot(2, 4);
  latest.turns[1].state = "failed";
  assert.equal(mergeSaved(latest, snapshot(2, 4), 4).turns[1].state, "done");
});

test("an older snapshot does not erase an unresolved follow-up or its recovery controls", () => {
  const failed = { state: "failed", query: "Bài hai", id: "pending", notice: "Kiểm tra lại" };
  const prev = snapshot(2);
  prev.turns[0].query = "Bài một";
  const current = { ...prev, turns: [...prev.turns, failed], draft: "Bài ba" };
  assert.equal(mergeSaved(current, prev, 2), current);
  const updated = snapshot(2,4);
  updated.turns[0].query="Bài một";
  updated.turns[1].query="Bài hai";
  updated.turns[1].answer="Đã xong";
  const restored = mergeSaved(current, updated, 4);
  assert.equal(restored.turns[1].state, "done");
  assert.equal(restored.draft, "Bài ba");
  assert.equal(mergeSaved({...current,draft:"Bài hai"},updated,4).draft,"");
});
