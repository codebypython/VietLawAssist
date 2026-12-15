const excluded =
  "button, [role='button'], form, input, textarea, select, svg, [hidden], [data-no-export], .sr-only:not([data-export-anchor])";
const blockTag = /^(?:ADDRESS|ARTICLE|ASIDE|BLOCKQUOTE|DETAILS|DIV|FIGURE|FOOTER|H[1-6]|HEADER|MAIN|P|SECTION|SUMMARY)$/;
const anchorId = /^#[A-Za-z0-9_.-]+$/;

export function exportHref(value: string | null): string | null {
  if (!value) return null;
  if (anchorId.test(value)) return value;
  try {
    const url = new URL(value);
    return url.protocol === "https:" && !url.username && !url.password ? url.href : null;
  } catch {
    return null;
  }
}

export function answerSnapshot(rootId: string): HTMLElement {
  const root = document.getElementById(rootId);
  if (!root || root.querySelector("[data-document-pending]")) throw new Error("Lời giải chưa sẵn sàng.");
  const snapshot = root.cloneNode(true) as HTMLElement;
  snapshot.removeAttribute("id");
  snapshot.querySelectorAll("[data-export-citation]").forEach((control) => {
    const href = exportHref(control.getAttribute("data-export-href"));
    const replacement = document.createElement(href ? "a" : "span");
    if (href) replacement.setAttribute("href", href);
    if (control.id) replacement.id = control.id;
    replacement.textContent =
      control.getAttribute("data-export-citation") || control.textContent;
    control.replaceWith(replacement);
  });
  snapshot.querySelectorAll<HTMLInputElement>("input[type='checkbox']").forEach((control) => {
    control.replaceWith(document.createTextNode(control.checked ? "☑ " : "☐ "));
  });
  snapshot.querySelectorAll(excluded).forEach((element) => element.remove());
  snapshot.querySelectorAll("details").forEach((element) => element.setAttribute("open", ""));
  snapshot.querySelectorAll<HTMLAnchorElement>("a").forEach((anchor) => {
    const href = exportHref(anchor.getAttribute("href"));
    if (href) anchor.setAttribute("href", href);
    else anchor.removeAttribute("href");
  });
  return snapshot;
}

export function mathText(node: Element): string {
  const parts = Array.from(node.children, mathText);
  switch (node.localName) {
    case "annotation":
    case "annotation-xml":
      return "";
    case "mfrac":
      return "(" + parts[0] + ")/(" + parts[1] + ")";
    case "msup":
      return parts[0] + "^(" + parts[1] + ")";
    case "msub":
      return parts[0] + "_(" + parts[1] + ")";
    case "msubsup":
      return parts[0] + "_(" + parts[1] + ")^(" + parts[2] + ")";
    case "msqrt":
      return "√(" + parts.join("") + ")";
    case "mroot":
      return "√[" + parts[1] + "](" + parts[0] + ")";
    case "mtable":
      return "[" + parts.join(" / ") + "]";
    case "mtr":
      return parts.join(", ");
    default:
      return parts.length ? parts.join("") : node.textContent ?? "";
  }
}

function nodeText(node: Node, depth = 0): string {
  if (!(node instanceof Element)) return node.nodeType === Node.TEXT_NODE ? node.textContent ?? "" : "";
  if (node.classList.contains("katex")) {
    const math = node.querySelector("math");
    if (math) return mathText(math);
  }
  if (node.tagName === "BR") return "\n";
  if (node.tagName === "HR") return "\n";
  if (node.tagName === "TABLE") {
    return "\n" + Array.from((node as HTMLTableElement).rows, (row) =>
      Array.from(row.cells, (cell) => nodeText(cell).trim().replace(/\s*\n\s*/g, " ")).join("\t"),
    ).join("\n") + "\n";
  }
  if (node.tagName === "OL" || node.tagName === "UL") {
    const start = (node as HTMLOListElement).start || 1;
    const indent = "  ".repeat(depth);
    const items = Array.from(node.children, (li, index) => {
      const children = Array.from(li.childNodes);
      const nested = children.filter((child) => child instanceof Element && /^(UL|OL)$/.test(child.tagName));
      const value = children.filter((child) => !nested.includes(child)).map((child) => nodeText(child, depth)).join("").trim();
      const prefix = node.tagName === "OL" ? String(start + index) + ". " : "• ";
      return indent + prefix + value + nested.map((child) => nodeText(child, depth + 1)).join("");
    });
    return "\n" + items.join("\n") + "\n";
  }
  if (node.tagName === "PRE") return "\n" + (node.textContent ?? "") + "\n";
  const text = Array.from(node.childNodes, (child) => nodeText(child, depth)).join("");
  if (node.tagName === "A") {
    const link = exportHref(node.getAttribute("href"));
    return link?.startsWith("https:") && link !== text ? text + " (" + link + ")" : text;
  }
  return blockTag.test(node.tagName) ? "\n" + text + "\n" : text;
}

export function answerPlainText(snapshot: HTMLElement): string {
  return nodeText(snapshot).replace(/[ \t]+\n/g, "\n").replace(/\n{3,}/g, "\n\n").trim();
}

const clipboardStyles = {
  "h1, h2, h3, h4, h5, h6": "font-weight:bold; margin:14pt 0 5pt; page-break-after:avoid",
  p: "margin:0 0 8pt",
  blockquote: "border-left:2px solid #466b9c; margin:8pt 0; padding:4pt 8pt",
  table: "width:100%; border-collapse:collapse; margin:8pt 0",
  "th, td": "border:1px solid #9da8b7; padding:5pt 7pt; vertical-align:top",
  th: "background:#edf2f7; font-weight:bold",
  a: "color:#1655a4; text-decoration:underline",
  ".callout, [role='alert']": "border-left:3px solid #a05a00; background:#fff6df; padding:7pt 9pt",
} as const;

export function answerClipboardHtml(snapshot: HTMLElement): string {
  const container = snapshot.cloneNode(true) as HTMLElement;
  container.querySelectorAll(".katex").forEach((element) => {
    const math = element.querySelector("math");
    if (math) element.replaceWith(math.cloneNode(true));
  });
  Object.entries(clipboardStyles).forEach(([selector, style]) => {
    container.querySelectorAll<HTMLElement>(selector).forEach((element) => {
      element.style.cssText += ";" + style;
    });
  });
  container.style.cssText += ";color:#172235;font:11pt/1.55 Cambria,Georgia,serif";
  return container.outerHTML;
}

/** Add the original exam to the detached snapshot shared by Word and print. */
export function prepareAnswerExport(snapshot: HTMLElement, title: string, question?: string) {
  if (!question?.trim()) return { snapshot, title };
  const document = snapshot.ownerDocument;
  const section = document.createElement("section");
  section.className = "export-question";
  const heading = document.createElement("h2");
  heading.textContent = "Đề bài";
  section.append(heading);
  for (const line of question.replace(/\r\n?/g, "\n").split("\n")) {
    const paragraph = document.createElement("p");
    paragraph.className = "export-question-line";
    paragraph.textContent = line;
    section.append(paragraph);
  }
  snapshot.prepend(section);
  return { snapshot, title: "Lời giải VietLaw" };
}

export function suggestedWordName(title: string): string {
  const name = title.replace(/[<>:"/\\|?*\u0000-\u001F\u007F]/g, " ").trim().slice(0, 80);
  return "VietLaw - " + (name || "Lời giải") + ".docx";
}

export async function printAnswer(snapshot: HTMLElement, title: string) {
  document.querySelector(".answer-print-sheet")?.remove();
  const sheet = document.createElement("article");
  sheet.className = "answer-print-sheet";
  const heading = document.createElement("h1");
  heading.textContent = title;
  const targets = new Set<string>();
  snapshot.querySelectorAll<HTMLElement>("[id]").forEach((target) => {
    targets.add(target.id);
    target.id = "print-" + target.id;
  });
  snapshot.querySelectorAll("a[href^='#']").forEach((link) => {
    const id = link.getAttribute("href")!.slice(1);
    if (targets.has(id)) link.setAttribute("href", "#print-" + id);
  });
  sheet.append(heading, snapshot);
  document.body.append(sheet);
  const remove = () => sheet.remove();
  window.addEventListener("afterprint", remove, { once: true });
  try {
    await document.fonts.ready;
    window.print();
  } catch (error) {
    window.removeEventListener("afterprint", remove);
    remove();
    throw error;
  }
}
