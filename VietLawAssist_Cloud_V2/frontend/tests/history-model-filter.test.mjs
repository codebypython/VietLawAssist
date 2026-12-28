import test from "node:test";
import assert from "node:assert/strict";
import { fresh, sessionMatchesModelFilter } from "../src/context/history.ts";

test("sessionMatchesModelFilter filters sessions by ALL, 7B, 14B, COMPARE, and BETA", () => {
  const s7b = fresh();
  s7b.turns.push({
    id: "t1",
    query: "Q1",
    mode: "AUTO",
    action: "auto",
    state: "done",
    modelType: "vietlaw-7b",
  });

  const s14b = fresh();
  s14b.turns.push({
    id: "t2",
    query: "Q2",
    mode: "AUTO",
    action: "auto",
    state: "done",
    telemetry: { model_type: "vietlaw-14b", model_label: "VietLaw 14B - Chuyên sâu" },
  });

  const sCompare = fresh();
  sCompare.turns.push({
    id: "t3",
    query: "Q3",
    mode: "AUTO",
    action: "auto",
    state: "done",
    compareResult: {
      query: "Q3",
      mode: "AUTO",
      results: [
        { model_key: "vietlaw-7b", model_name: "7b", model_label: "7B", status: "ok", answer: "a", citations: [] },
        { model_key: "vietlaw-14b", model_name: "14b", model_label: "14B", status: "ok", answer: "b", citations: [] },
      ],
    },
  });

  const sBeta = fresh();
  sBeta.turns.push({
    id: "t4",
    query: "Q4",
    mode: "AUTO",
    action: "auto",
    state: "done",
    modelType: "vietlaw-3b-beta",
  });

  assert.equal(sessionMatchesModelFilter(s7b, "ALL"), true);
  assert.equal(sessionMatchesModelFilter(s7b, "7B"), true);
  assert.equal(sessionMatchesModelFilter(s7b, "14B"), false);
  assert.equal(sessionMatchesModelFilter(s14b, "14B"), true);
  assert.equal(sessionMatchesModelFilter(s14b, "7B"), false);
  assert.equal(sessionMatchesModelFilter(sCompare, "COMPARE"), true);
  assert.equal(sessionMatchesModelFilter(sCompare, "14B"), true);
  assert.equal(sessionMatchesModelFilter(sBeta, "BETA"), true);
  assert.equal(sessionMatchesModelFilter(sBeta, "7B"), false);
});
