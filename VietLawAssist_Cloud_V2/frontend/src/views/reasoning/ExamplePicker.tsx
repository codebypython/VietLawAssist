import { useState } from "react";
import { ArrowUpRight } from "lucide-react";
import { PracticeDownload } from "@/components/PracticeDownload";
import { examples } from "./constants";

// Only the general prompts match the old development fixtures.
export function useExampleSet() {
  return useState(__MOCK__ ? "general" : "statute");
}
export type ExampleSet = ReturnType<typeof useExampleSet>;

export function ExamplePicker({
  selection: [list, setList],
  heading,
  choose,
}: {
  selection: ExampleSet;
  heading: string;
  choose: (query: string, mode: string) => void;
}) {
  return (
    <>
      <div className="section-head example-head">
        <h2>{heading}</h2>
        <div className="example-tools">
          <select aria-label="Bộ đề mẫu" value={list} onChange={(e) => setList(e.target.value)}>
            <option value="statute">Theo điều luật</option>
            <option value="general">Tổng hợp</option>
          </select>
          <PracticeDownload />
        </div>
      </div>
      <div className="examples">
        {examples.map((base) => {
          const { icon: Icon, theme, title } = base;
          const { hint, query, mode } = list === "general" ? base : base.statute;
          return (
            <button
              type="button"
              className="example"
              key={title}
              onClick={() => choose(query, mode)}
            >
              <span className={"tile " + theme}>
                <Icon />
              </span>
              <ArrowUpRight className="arrow" size={16} />
              <strong>{title}</strong>
              <span className="sub">{hint}</span>
            </button>
          );
        })}
      </div>
    </>
  );
}
