import {
  AlignmentType,
  Bookmark,
  BorderStyle,
  Document,
  ExternalHyperlink,
  HeadingLevel,
  InternalHyperlink,
  LevelFormat,
  Math as WordMath,
  MathFraction,
  MathRadical,
  MathRun,
  MathSubScript,
  MathSubSuperScript,
  MathSuperScript,
  Packer,
  Paragraph,
  Table,
  TableCell,
  TableLayoutType,
  TableRow,
  TextRun,
  WidthType,
  type ILevelsOptions,
  type IParagraphOptions,
  type IRunOptions,
  type MathComponent,
  type ParagraphChild,
} from "docx";
import { exportHref, mathText } from "./answer-document.ts";

type WordBlock = Paragraph | Table;
type BlockOptions = Omit<IParagraphOptions, "text" | "children">;
type ExportContext = {
  bookmarks: Map<string, string>;
  lists: { reference: string; levels: ILevelsOptions[] }[];
};

const headings = [
  HeadingLevel.HEADING_1,
  HeadingLevel.HEADING_2,
  HeadingLevel.HEADING_3,
  HeadingLevel.HEADING_4,
  HeadingLevel.HEADING_5,
  HeadingLevel.HEADING_6,
];

function mathRuns(element: Element): MathComponent[] {
  if (element.localName === "annotation" || element.localName === "annotation-xml") return [];
  const children = Array.from(element.children, mathRuns);
  const child = (index: number) => children[index] ?? [];
  switch (element.localName) {
    case "mfrac":
      return [new MathFraction({ numerator: child(0), denominator: child(1) })];
    case "msup":
      return [new MathSuperScript({ children: child(0), superScript: child(1) })];
    case "msub":
      return [new MathSubScript({ children: child(0), subScript: child(1) })];
    case "msubsup":
      return [new MathSubSuperScript({ children: child(0), subScript: child(1), superScript: child(2) })];
    case "msqrt":
      return [new MathRadical({ children: children.flat() })];
    case "mroot":
      return [new MathRadical({ children: child(0), degree: child(1) })];
    case "mtable":
      return [new MathRun(mathText(element))];
    default:
      return children.length ? children.flat() : [new MathRun(element.textContent ?? "")];
  }
}

function textRuns(value: string, options: IRunOptions, preserveWhitespace = false): TextRun[] {
  if (!preserveWhitespace) {
    return value ? [new TextRun({ ...options, text: value.replace(/\s+/g, " ") })] : [];
  }
  return value.split("\n").map((text, index) => new TextRun({ ...options, text, break: index ? 1 : 0 }));
}

function inline(node: Node, context: ExportContext, options: IRunOptions = {}): ParagraphChild[] {
  if (!(node instanceof Element))
    return node.nodeType === Node.TEXT_NODE ? textRuns(node.textContent ?? "", options) : [];
  if (node.classList.contains("katex")) {
    const math = node.querySelector("math");
    if (math) {
      const mathText = (math.textContent ?? "").replace(/\s+/g, " ").trim();
      const hasVietnamese = /[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđÀÁẠẢÃÂẦẤẬẨẪĂẰẮẶẲẴÈÉẸẺẼÊỀẾỆỂỄÌÍỊỈĨÒÓỌỎÕÔỒỐỘỔỖƠỜỚỢỞỠÙÚỤỦŨƯỪỨỰỬỮỲÝỴỶỸĐ]/.test(mathText);
      if (hasVietnamese) {
        const annot = node.querySelector("annotation");
        const fallback = (annot?.textContent ?? mathText)
          .replace(/\\text\{([^}]*)\}/g, "$1")
          .replace(/\\frac\{([^}]*)\}\{([^}]*)\}/g, "$1/$2")
          .replace(/\\times/g, "×")
          .replace(/\\div/g, "÷")
          .replace(/\\approx/g, "≈")
          .replace(/[{}]/g, "")
          .replace(/\s+/g, " ")
          .trim();
        return textRuns(fallback || mathText, options);
      }
      return [new WordMath({ children: mathRuns(math) })];
    }
  }
  if (node.tagName === "BR") return [new TextRun({ break: 1 })];

  const style: IRunOptions = {
    ...options,
    ...(/^(B|STRONG)$/.test(node.tagName) ? { bold: true } : {}),
    ...(/^(I|EM)$/.test(node.tagName) ? { italics: true } : {}),
    ...(/^(S|DEL)$/.test(node.tagName) ? { strike: true } : {}),
    ...(node.tagName === "CODE" ? { font: "Consolas" } : {}),
  };
  const href = node.tagName === "A" ? exportHref(node.getAttribute("href")) : null;
  const internal = href?.startsWith("#") ? context.bookmarks.get(href.slice(1)) : undefined;
  const external = href?.startsWith("https:") ? href : undefined;
  const linkStyle = internal || external ? { ...style, style: "Hyperlink" } : style;
  let children = Array.from(node.childNodes).flatMap((child) => inline(child, context, linkStyle));
  if (internal) children = [new InternalHyperlink({ anchor: internal, children })];
  if (external) children = [new ExternalHyperlink({ link: external, children })];
  return bookmark(node, children, context);
}

function bookmark(node: Element, children: ParagraphChild[], context: ExportContext): ParagraphChild[] {
  const id = context.bookmarks.get(node.id);
  return id ? [new Bookmark({ id, children })] : children;
}

function paragraph(element: Element, context: ExportContext, options: BlockOptions = {}, run: IRunOptions = {}) {
  const body = Array.from(element.childNodes).flatMap((child) => inline(child, context, run));
  return new Paragraph({ ...options, children: bookmark(element, body, context) });
}

function wordTable(table: HTMLTableElement, context: ExportContext): Table {
  const rows = Array.from(table.rows);
  const count = Math.max(1, ...rows.map((row) => Array.from(row.cells).reduce((n, cell) => n + cell.colSpan, 0)));
  const width = Math.floor((11906 - 2 * 850) / count);
  return new Table({
    width: { size: 100, type: WidthType.PERCENTAGE },
    layout: TableLayoutType.FIXED,
    columnWidths: Array(count).fill(width),
    margins: { top: 100, bottom: 100, left: 110, right: 110, marginUnitType: WidthType.DXA },
    rows: rows.map((row) => new TableRow({
      tableHeader: row.parentElement?.tagName === "THEAD",
      children: Array.from(row.cells, (cell) => {
        const heading = cell.tagName === "TH";
        const alignment = cell.align === "right" ? AlignmentType.RIGHT
          : cell.align === "center" ? AlignmentType.CENTER : undefined;
        return new TableCell({
          children: [paragraph(cell, context, { alignment, spacing: { after: 0 } }, { bold: heading, size: 19 })],
          ...(heading ? { shading: { fill: "EDF2F7" } } : {}),
          columnSpan: cell.colSpan,
          width: { size: width * cell.colSpan, type: WidthType.DXA },
        });
      }),
    })),
  });
}

function wordList(list: HTMLOListElement | HTMLUListElement, context: ExportContext, depth: number): WordBlock[] {
  const ordered = list instanceof HTMLOListElement;
  const reference = "list-" + String(context.lists.length + 1);
  const indent = (depth + 1) * 300;
  context.lists.push({
    reference,
    levels: [{
      level: 0,
      format: ordered ? LevelFormat.DECIMAL : LevelFormat.BULLET,
      text: ordered ? "%1." : "•",
      start: ordered ? list.start : 1,
      alignment: AlignmentType.LEFT,
      style: { paragraph: { indent: { left: indent, hanging: 210 } } },
    }],
  });
  return Array.from(list.children).flatMap((item) => {
    const nested = Array.from(item.children).filter(isList);
    const rest = item.cloneNode(true) as Element;
    Array.from(rest.children).filter(isList).forEach((child) => child.remove());
    const content = blocks(rest, context, depth, { indent: { left: indent } });
    // Word numbers paragraphs, never tables. Keep the marker and the real grid separately.
    if (content[0] instanceof Table) {
      return [
        new Paragraph({ numbering: { reference, level: 0 }, keepNext: true }),
        ...content,
        ...nested.flatMap((child) => wordList(child, context, depth + 1)),
      ];
    }
    if (content.length <= 1) {
      const children = Array.from(rest.childNodes).flatMap((child) => inline(child, context));
      return [
        new Paragraph({ numbering: { reference, level: 0 }, children: bookmark(rest, children, context) }),
        ...nested.flatMap((child) => wordList(child, context, depth + 1)),
      ];
    }
    const first = rest.firstElementChild;
    if (first?.tagName === "P")
      content[0] = paragraph(first, context, { numbering: { reference, level: 0 } });
    return [...content, ...nested.flatMap((child) => wordList(child, context, depth + 1))];
  });
}

function isList(element: Element): element is HTMLOListElement | HTMLUListElement {
  return element.tagName === "OL" || element.tagName === "UL";
}

function blocks(container: Element, context: ExportContext, depth = 0, style: BlockOptions = {}): WordBlock[] {
  const output: WordBlock[] = [];
  let pending: ParagraphChild[] = [];
  function flush() {
    if (pending.length > 0) output.push(new Paragraph({ ...style, children: pending }));
    pending = [];
  }
  Array.from(container.childNodes).forEach((node) => {
    if (!(node instanceof HTMLElement)) {
      if (node.textContent?.trim() || pending.length > 0) pending.push(...inline(node, context));
      return;
    }
    const { tagName } = node;
    if (isList(node)) {
      flush();
      output.push(...wordList(node, context, depth));
    } else if (node instanceof HTMLTableElement) {
      flush();
      output.push(wordTable(node, context));
    } else if (/^H[1-6]$/.test(tagName)) {
      flush();
      output.push(paragraph(node, context, { ...style, heading: headings[Number(tagName[1]) - 1] }));
    } else if (tagName === "P" && node.classList.contains("export-question-line")) {
      flush();
      output.push(new Paragraph({
        ...style,
        spacing: { after: 30, line: 280 },
        children: [new TextRun({ text: node.textContent ?? "" })],
      }));
    } else if (tagName === "P" || tagName === "SUMMARY") {
      flush();
      output.push(paragraph(node, context, style, { bold: tagName === "SUMMARY" }));
    } else if (tagName === "PRE") {
      flush();
      output.push(new Paragraph({
        ...style,
        children: textRuns(node.textContent ?? "", { font: "Consolas", size: 19 }, true),
      }));
    } else if (tagName === "HR") {
      flush();
      output.push(new Paragraph({ border: { bottom: { color: "AEBCCC", style: BorderStyle.SINGLE } } }));
    } else if (tagName === "BLOCKQUOTE" || node.classList.contains("callout") || node.getAttribute("role") === "alert") {
      flush();
      const warning = tagName !== "BLOCKQUOTE";
      output.push(...blocks(node, context, depth, {
        ...style,
        border: { left: { style: BorderStyle.SINGLE, color: warning ? "B67823" : "466B9C", size: 12, space: 7 } },
        shading: { fill: warning ? "FFF6DF" : "F0F4F9" },
      }));
    } else if (/^(ARTICLE|ASIDE|DETAILS|DIV|FIGURE|FOOTER|HEADER|MAIN|SECTION)$/.test(tagName)) {
      flush();
      const id = context.bookmarks.get(node.id);
      if (id) output.push(new Paragraph({ children: [new Bookmark({ id, children: [] })] }));
      output.push(...blocks(node, context, depth, style));
    } else {
      pending.push(...inline(node, context));
    }
  });
  flush();
  return output;
}

export async function answerWordFile(snapshot: HTMLElement, title: string): Promise<Blob> {
  const bookmarks = new Map(Array.from(snapshot.querySelectorAll("[id]"), (element, index) => [
    element.id, "VietLaw" + (index + 1),
  ]));
  const context: ExportContext = { bookmarks, lists: [] };
  const children = blocks(snapshot, context);
  const document = new Document({
    title,
    creator: "VietLawAssist",
    styles: {
      default: {
        document: {
          run: { font: "Cambria", size: 22, language: { value: "vi-VN" } },
          paragraph: { spacing: { after: 150, line: 300 } },
        },
      },
    },
    numbering: { config: context.lists },
    sections: [{
      properties: {
        page: {
          size: { width: 11906, height: 16838 },
          margin: { top: 850, left: 850, right: 850, bottom: 850 },
        },
      },
      children: [new Paragraph({ text: title, heading: HeadingLevel.TITLE }), ...children],
    }],
  });
  return Packer.toBlob(document);
}
