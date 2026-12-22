import { test } from "node:test";
import assert from "node:assert/strict";
import { jumpToExamPart } from "../src/context/exam-jump.ts";

function view() {
  const focusListeners = new Set();
  const doc = {
    activeElement: undefined,
    addEventListener(name, fn) { assert.equal(name, "focusin"); focusListeners.add(fn); },
    removeEventListener(name, fn) { assert.equal(name, "focusin"); focusListeners.delete(fn); },
  };
  const makeElement = (textContent = "") => ({
    isConnected: true, textContent, ownerDocument: doc, scrolls: 0,
    focus() {
      doc.activeElement = this;
      for (const fn of focusListeners) fn({ target: this });
    },
    scrollIntoView() { this.scrolls++; },
  });
  const trigger = makeElement();
  const elsewhere = makeElement();
  const heading = makeElement("Ý c");
  const details = { open: false };
  let pending = true;
  let headings = [];
  const body = Object.assign(makeElement(), {
    closest(selector) { assert.equal(selector, "details"); return details; },
    querySelector(selector) { assert.equal(selector, "[data-document-pending]"); return pending ? {} : null; },
    querySelectorAll() { return headings; },
  });
  let tick;
  let active = false;
  const watch = (target, update) => {
    assert.equal(target, body);
    tick = update;
    active = true;
    return () => { active = false; };
  };
  return {
    active: () => active, countListeners: () => focusListeners.size,
    render({ withHeading = true } = {}) {
      pending = false;
      headings = withHeading ? [heading] : [];
      tick?.();
    },
    attempt: () => jumpToExamPart(body, trigger, "Y\u0301 c", watch),
    doc, trigger, elsewhere, heading, body, details,
  };
}

test("a jump requested before saved Markdown renders completes on the requested heading", () => {
  const v = view();
  v.attempt();
  assert.ok(v.details.open);
  assert.equal(v.doc.activeElement, v.trigger);
  assert.equal(v.body.scrolls, 0);
  assert.ok(v.active());
  v.render();
  assert.equal(v.doc.activeElement, v.heading);
  assert.equal(v.heading.tabIndex, -1);
  assert.equal(v.heading.scrolls, 1);
  assert.equal(v.active(), false);
  assert.equal(v.countListeners(), 0);
});

test("a pending jump cannot move focus after React replaces the selected turn", () => {
  const v = view();
  const cancel = v.attempt();
  cancel();
  v.render();
  assert.equal(v.heading.scrolls, 0);
  assert.equal(v.active(), false);
  assert.equal(v.countListeners(), 0);
});

test("focus leaving the activated button cancels even if that button regains focus", () => {
  const v = view();
  v.attempt();
  v.elsewhere.focus();
  v.trigger.focus();
  v.render();
  assert.equal(v.doc.activeElement, v.trigger);
  assert.equal(v.heading.scrolls, 0);
});

test("document changes cancel the old jump when no React cleanup has run yet", () => {
  const v = view();
  v.attempt();
  v.body.isConnected = false;
  v.render();
  assert.equal(v.heading.scrolls, 0);
  assert.equal(v.countListeners(), 0);
});

test("a rendered answer with no matching heading retains the body fallback", () => {
  const v = view();
  v.render({ withHeading: false });
  v.attempt();
  assert.equal(v.doc.activeElement, v.body);
  assert.equal(v.body.scrolls, 1);
  assert.equal(v.active(), false);
});