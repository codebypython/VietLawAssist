// A small architectural engraving. All strokes scale with the reading column.
export default function Court() {
  return (
    <svg
      aria-hidden="true"
      className="court"
      viewBox="0 0 398 172"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
    >
      <defs>
        <pattern
          id="hatch"
          width="4"
          height="4"
          patternUnits="userSpaceOnUse"
          patternTransform="rotate(40)"
        >
          <path d="M0 0V4" stroke="currentColor" opacity=".48" />
        </pattern>
        <g id="pillar" strokeWidth="1.2">
          <path
            d="M-8 0h16v3H-8zM-6 3h12v3H-6zM-5 6h10l1 47H-6zM-7 53H7v3H-7zM-9 56H9v3H-9z"
            fill="var(--paper)"
          />
          <path d="M-3 8v43M0 8v43M3 8v43" strokeWidth=".8" />
        </g>
        <g id="cypress">
          <path d="M0 0v-55M0-5C-11-8-7-33-1-65Q12-13 0-5Z" fill="url(#hatch)" strokeWidth="1" />
          <path d="M0-15l5-8M0-22l-5-7M0-30l4-7M0-37l-3-6" strokeWidth=".7" />
        </g>
      </defs>
      <circle cx="295" cy="70" r="54" fill="var(--sun)" />
      <g stroke="currentColor" strokeLinejoin="round" strokeLinecap="round">
        <g opacity=".38">
          <path d="M31 88h108M46 83h40M60 78h58M280 40h83M316 35h63M314 46h26M84 48h60M10 129h98M18 124h57M335 113h55M321 118h55" />
          <path
            d="M4 143q30-14 60-12l57-30 30 20 52-28 31 37 76-32 22 11 33-14 30 15M32 148l42-9 39-16 48 11 111-10 52-11 30 13 30-7"
            fill="url(#hatch)"
          />
        </g>
        <path d="M88 34q6 0 10 6 0-6 7-9m6-11q6 0 8 4 2-4 6-5m204 48q6 1 9 5 1-5 7-7" />
        <g opacity=".78">
          <use href="#cypress" x="92" y="155" />
          <use href="#cypress" transform="translate(73 155) scale(.75)" />
          <use href="#cypress" transform="translate(320 155) scale(1.26)" />
          <use href="#cypress" transform="translate(340 155) scale(.87)" />
          <use href="#cypress" transform="translate(355 155) scale(.61)" />
        </g>
        <g strokeWidth="1.4">
          <path d="M124 78h162v64H124z" fill="var(--sky)" />
          <path d="M124 78h162v64H124z" fill="url(#hatch)" />
          {[137, 164, 191, 218, 245, 272].map((x) => (
            <use key={x} href="#pillar" x={x} y="80" />
          ))}
          <path
            d="M116 68h177v5H116zM120 73h169v7H120zM119 139h171v5H119zM114 144h181v5H114zM109 149h191v5H109zM103 154h203v5H103z"
            fill="var(--paper)"
          />
          <path d="M123 76.5h163" strokeDasharray="2 3" />
          <path d="M109 68l95.5-47L300 68z" fill="var(--paper)" />
          <path d="M125 64l79.5-38L284 64z" fill="url(#hatch)" />
          <path d="M140 61l64.5-30L269 61z" fill="var(--paper)" />
          <path d="M204 37v21m-6 0h12m-18-15h24m-24 0-5 10a6 4 0 0 0 10 0l-5-10m24 0-5 10a6 4 0 0 0 10 0l-5-10M187 53h10m14 0h10" />
          <path d="M37 159h324m-293 4h253m-203 4h132" opacity=".7" />
        </g>
      </g>
    </svg>
  );
}
