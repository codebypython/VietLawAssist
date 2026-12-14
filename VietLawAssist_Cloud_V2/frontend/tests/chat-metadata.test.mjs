import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequestId, publicChatMetadata, validRequestId } from "../src/context/chat-metadata.ts";
import { finishTurn, savedReply } from "../src/context/history.ts";

test("each newly submitted question gets a UUIDv4", () => {
  const ids = new Set(Array.from({length: 20}, createRequestId));
  assert.equal(ids.size, 20);
  for (const id of ids) assert.equal(validRequestId(id), id);
});

test("structured chat metadata retains only supported public display data", () => {
  const meta = publicChatMetadata({
    interpretation: {
      mode: "CIVIL_INHERIT",
      facts: { separate_assets_vnd: 0, named: {label: "Người thân", value: ["B", "C"]}, will: false, invalid: null },
      assumptions: ["Nghĩa vụ tài sản chưa được nêu.", 42],
      demands: [{span: {text: "Tính suất theo pháp luật."}}],
      private_note: "PRIVATE",
    },
    evidence_coverage: { packed_count: 3, required_count: 5, kept_required_count: 2, missing_required: ["Điều 651"] },
    stage_timings_ms: {rag: 0, generate: 3800, broken: -12, "secret.url": 1},
    repaired: false,
  });
  assert.deepEqual(meta.interpretation.facts.map(({label, value}) => [label, value]),
    [["separate_assets_vnd", 0], ["Người thân", "B, C"], ["will", false]]);
  assert.deepEqual(meta.interpretation.sub_questions, ["Tính suất theo pháp luật."]);
  assert.equal(meta.evidence_coverage.available, 2);
  assert.deepEqual(meta.evidence_coverage.missing, ["Điều 651"]);
  assert.deepEqual(meta.stage_timings_ms, {rag: 0, generate: 3800});
  assert.equal(meta.repaired, false);
  const packed = publicChatMetadata({evidence_coverage: {
    packed: 6, available: 8, required: 2, required_total: 2, required_retained: 1,
    missing_ids: ["BLDS_651"],
  }}).evidence_coverage;
  assert.deepEqual(packed, {packed: 6, total: 8, required: 2, available: 1, missing: ["BLDS_651"]});
  const withUnknown = publicChatMetadata({interpretation: {facts: [
    {name: "debts_vnd", value: null, status: "not_stated"},
    {name: "spouse", value: "B", status: "stated", spans: [{source: "previous"}]},
  ]}});
  assert.equal(withUnknown.interpretation.facts[0].value, null);
  assert.equal(withUnknown.interpretation.facts[1].fromPrevious, true);
  assert.deepEqual(publicChatMetadata(withUnknown), withUnknown);
  assert.ok(!JSON.stringify(meta).includes("PRIVATE"));
});

test("storage and replay retain the request identity across recovery", () => {
  const requestId = createRequestId();
  const otherId = createRequestId();
  const waiting = {id: "local", mode: "AUTO", query: "Đề", state: "waiting", action: "auto", requestId};
  const turn = finishTurn(waiting, {
    answer: "Kết luận", sessionId: "sess_a",
    provenance: {interpretation: {intent: "Chia di sản"}},
    telemetry: {turn_id: 1, outcome: "answer", request_id: requestId, model_revision: "fixture"},
  });
  assert.equal(turn.state, "done");
  assert.equal(turn.requestId, requestId);
  assert.equal(turn.provenance.interpretation.intent, "Chia di sản");
  assert.equal(turn.telemetry.model_revision, "fixture");
  const previous = {serverId: "sess_a", turns: []};
  const stored = {...previous, turns: [turn]};
  assert.equal(savedReply(stored, previous, "Đề", 1, requestId, true), turn);
  assert.equal(savedReply(stored, previous, "Đề", 1, otherId, true), undefined);
  const legacy = {...stored, turns: [{...turn, requestId: undefined}]};
  assert.equal(savedReply(legacy, previous, "Đề", 1, requestId, true), undefined);
  assert.ok(savedReply(legacy, previous, "Đề", 1, requestId));
});
