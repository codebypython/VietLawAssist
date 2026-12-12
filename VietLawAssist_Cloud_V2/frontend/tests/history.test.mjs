import { test } from "node:test";
import assert from "node:assert/strict";
import {
  restore,
  fresh,
  reconcileDeletedSession,
  currentKey,
  previousKey,
  publicTurn,
  priorHistory,
} from "../src/context/history.ts";
const old = JSON.stringify([
  {
    id: "sess_demo",
    title: "Gốc",
    messages: [
      { id: "welcome", role: "assistant" },
      { id: "a", role: "user", content: "câu hỏi" },
      {
        id: "b",
        role: "assistant",
        think: "PRIVATE",
        answer: "<think>PRIVATE</think>đáp",
        telemetry: { turn_id: 4, endpoint: "PRIVATE", guardrail: "PRIVATE" },
      },
    ],
  },
]);
test("migrate prior history without internal reasoning or telemetry", () => {
  const { sessions } = restore((k) => (k === previousKey ? old : null));
  assert.equal(sessions[0].serverId, "sess_demo");
  assert.equal(sessions[0].turns[0].answer, "đáp");
  assert.ok(!JSON.stringify(sessions).includes("PRIVATE"));
  assert.deepEqual(priorHistory(sessions[0]), [
    { role: "user", content: "câu hỏi" },
    { role: "assistant", content: "đáp" },
  ]);
});
test("invalid storage never overwrites original", () => {
  for (const input of ["{", "[]", "[{}]", '{"sessions":[{"id":"1"}]}'])
    assert.ok(restore(() => input).locked);
  assert.ok(
    restore(() => {
      throw Error();
    }).locked,
  );
});
test("recover interrupted turns without re-sending", () => {
  const { sessions } = restore(() => null);
  sessions[0].turns = [{ id: "new", query: "q", state: "waiting", mode: "AUTO", action: "auto" }];
  const data = JSON.stringify({ sessions, activeId: sessions[0].id });
  const recovered = restore((k) => (k === currentKey ? data : null)).sessions[0];
  assert.equal(recovered.turns[0].state, "failed");
  assert.equal(recovered.draft, "q");
  assert.deepEqual(priorHistory(recovered), []);
});
test("public fields only and no incomplete reasoning", () => {
  const t = publicTurn({
    id: "a",
    query: "b",
    answer: "Nội dung<think>PRIVATE",
    state: "done",
    anchor: { status: "CONDITIONAL", debug: "PRIVATE" },
    provenance: { statutory_hits: [{ title: "Đề", prompt: "PRIVATE" }] },
    telemetry: { rejected_draft_audits: ["PRIVATE"] },
  });
  assert.equal(t.answer, "Nội dung");
  assert.ok(!JSON.stringify(t).includes("PRIVATE"));
});
test("published clauses, conditions, numeric table and conservation survive serialization", () => {
  const raw = {
    id: "id",
    query: "q",
    state: "done",
    answer: "Đề",
    telemetry: {
      outcome: "answer",
      guardrail: {
        citations: [{ verified: true, article_id: "law", clause_number: 2, private: "PRIVATE" }],
      },
    },
    anchor: {
      status: "CONDITIONAL",
      arithmetic_steps: ["Từng bước"],
      assumptions: ["Nếu …"],
      structured_table: [{ amount_vnd: 1200000000 }],
      state_escheat_622_vnd: 0,
    },
  };
  const saved = publicTurn(raw);
  assert.equal(saved.telemetry.guardrail.citations[0].clause_number, 2);
  assert.equal(saved.anchor.arithmetic_steps[0], "Từng bước");
  assert.equal(saved.anchor.state_escheat_622_vnd, 0);
  assert.equal(saved.anchor.structured_table[0].amount_vnd, 1200000000);
  assert.ok(!JSON.stringify(saved).includes("PRIVATE"));
  assert.deepEqual(
    JSON.parse(JSON.stringify(publicTurn(saved))),
    JSON.parse(JSON.stringify(saved)),
  );
});
test("exclude rejected citations and non-public columns from saved evidence", () => {
  const input = {
    id: "a",
    query: "q",
    state: "done",
    answer: "Kết quả",
    telemetry: {
      outcome: "answer",
      guardrail: {
        audit_target: "rejected_candidate",
        citations: [{ verified: true, article_id: "PRIVATE", clause_number: 2 }],
      },
    },
    anchor: {
      structured_table: [
        { name: "A", amount_vnd: 33, private_note: "PRIVATE", unknown_field: "PRIVATE" },
      ],
    },
  };
  const visible = publicTurn(input);
  assert.equal(visible.telemetry.guardrail, undefined);
  assert.deepEqual(visible.anchor.structured_table, [{ name: "A", amount_vnd: 33 }]);
  assert.ok(!JSON.stringify(visible).includes("PRIVATE"));
});

test("strip attributed private blocks, including an interrupted end tag", () => {
  const hidden = publicTurn({
    id: "1",
    query: "Đề",
    state: "done",
    answer: '<think class="draft">PRIVATE</think>Đáp án<think >PRIVATE',
  });
  assert.equal(hidden.answer, "Đáp án");
});
test("reconcile server deletion without discarding concurrent work", () => {
  const removed = { ...fresh("Đề"), serverId: "sess_server" };
  const other = fresh("Bài khác");
  const latest = JSON.stringify({
    sessions: [{ ...removed, draft: "Nháp thay đổi" }, other],
    activeId: removed.id,
  });
  const result = JSON.parse(reconcileDeletedSession(latest, removed));
  assert.equal(result.sessions[0].draft, "Nháp thay đổi");
  assert.equal(result.sessions[0].serverId, undefined);
  assert.equal(result.activeId, result.sessions[0].id);
  assert.notEqual(result.activeId, removed.id);
  assert.deepEqual(result.sessions[1], other);
  assert.throws(() => reconcileDeletedSession("{", removed));
});
