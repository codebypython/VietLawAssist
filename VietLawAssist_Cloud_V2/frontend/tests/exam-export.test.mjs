import { test } from "node:test";
import assert from "node:assert/strict";
import JSZip from "jszip";
import { prepareAnswerExport } from "../src/components/answer-document.ts";

class StubElement {
  childNodes = [];
  id = "";
  constructor(tag, doc) { this.tagName = tag.toUpperCase(); this.ownerDocument = doc; }
  set className(name) { this.classList = { contains: (value) => value === name }; }
  classList = { contains: () => false };
  set textContent(value) { this.childNodes = [{ nodeType: 3, textContent: value }]; }
  get textContent() { return this.childNodes.map((node) => node.textContent).join(""); }
  getAttribute() { return null; }
  prepend(node) { this.childNodes.unshift(node); }
  append(node) { this.childNodes.push(node); }
  querySelectorAll(selector) { assert.equal(selector, "[id]"); return []; }
}
const dom = { createElement: (tag) => new StubElement(tag, dom) };
globalThis.HTMLElement = StubElement;
globalThis.Element = StubElement;
globalThis.HTMLTableElement = class TestTable extends StubElement {};
globalThis.Node = { TEXT_NODE: 3 };

const begin = "Nhân vật, quan hệ, mốc thời gian, tài sản. ";
const longLine = begin.repeat(80) + "Kết thúc dòng dài.";
const question = ["Câu 1. Đọc đề:", longLine, "", "  a) Giải giả thiết.", "  b) Nêu Điều 66 & khoản 2.",
  "Câu 2. Yêu cầu áp chót.", "Ý cuối ĐỀ-ÚLTIMO-123."].join("\r\n");
const titleExcerpt = question.slice(0, 100);

function answer() {
  const root = dom.createElement("div");
  const solution = dom.createElement("p");
  solution.textContent = "KẾT QUẢ SAU TOÀN BỘ ĐỀ.";
  root.append(solution);
  return root;
}

test("the printable snapshot preserves every original line before the answer", () => {
  const output = prepareAnswerExport(answer(), titleExcerpt, question);
  const [section, solution] = output.snapshot.childNodes;
  assert.equal(output.title, "Lời giải VietLaw");
  assert.equal(section.childNodes[0].textContent, "Đề bài");
  assert.deepEqual(section.childNodes.slice(1).map((line) => line.textContent), question.split("\r\n"));
  assert.match(solution.textContent, /^KẾT QUẢ/);
  const single = answer();
  assert.deepEqual(prepareAnswerExport(single, "Câu hỏi ngắn"), { snapshot: single, title: "Câu hỏi ngắn" });
  assert.equal(single.childNodes.length, 1);
});

test("generated Word XML has the original line breaks, final requirement, and the answer in order", async () => {
  const { answerWordFile } = await import("../src/components/answer-word.ts");
  const { snapshot, title } = prepareAnswerExport(answer(), titleExcerpt, question);
  const blob = await answerWordFile(snapshot, title);
  const doc = await JSZip.loadAsync(await blob.arrayBuffer());
  const xml = await doc.file("word/document.xml").async("text");
  const paragraphs = [...xml.matchAll(/<w:p(?:\s[^>]*)?>([\s\S]*?)<\/w:p>/g)].map((match) => match[1]);
  assert.equal(paragraphs.length, question.split("\r\n").length + 3);
  const body = paragraphs.map((p) => p.match(/<w:t(?:\s[^>]*)?>([^<]*)<\/w:t>/)?.[1] ?? "");
  assert.deepEqual(body, ["Lời giải VietLaw", "Đề bài",
    ...question.split("\r\n").map((line) => line.replaceAll("&", "&amp;")), "KẾT QUẢ SAU TOÀN BỘ ĐỀ."]);
});
