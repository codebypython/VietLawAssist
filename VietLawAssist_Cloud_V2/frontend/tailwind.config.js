/** @type {import('tailwindcss').Config} */
export default {
  darkMode: ["selector", '[data-theme="dark"]'],
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        frost: {
          canvas: "rgb(var(--color-frost-canvas) / <alpha-value>)",
          rail: "rgb(var(--color-frost-rail) / <alpha-value>)",
          surface: "rgb(var(--color-frost-surface) / <alpha-value>)",
          elevated: "rgb(var(--color-frost-elevated) / <alpha-value>)",
          border: "rgb(var(--color-frost-border) / <alpha-value>)",
          hairline: "rgb(var(--color-frost-hairline) / <alpha-value>)",
          primary: "rgb(var(--color-frost-primary) / <alpha-value>)",
          secondary: "rgb(var(--color-frost-secondary) / <alpha-value>)",
          muted: "rgb(var(--color-frost-muted) / <alpha-value>)",
          accent: "rgb(var(--color-frost-accent) / <alpha-value>)",
          slate: "rgb(var(--color-frost-slate) / <alpha-value>)",
          success: "rgb(var(--color-frost-success) / <alpha-value>)",
          warning: "rgb(var(--color-frost-warning) / <alpha-value>)",
          danger: "rgb(var(--color-frost-danger) / <alpha-value>)",
        },
      },
      fontFamily: {
        sans: ['"Inter"', '"Segoe UI"', '"Roboto"', "system-ui", "-apple-system", "sans-serif"],
        serif: ['"Cambria"', '"Times New Roman"', '"Source Serif 4"', "serif"],
        mono: ['"JetBrains Mono"', '"Cascadia Mono"', '"Consolas"', "monospace"],
      },
      boxShadow: {
        "frost-sm": "0 1px 2px 0 rgb(0 0 0 / 0.04)",
        "frost-md": "0 4px 16px -4px rgb(0 0 0 / 0.08), 0 1px 3px 0 rgb(0 0 0 / 0.04)",
        "frost-panel": "0 1px 3px 0 rgb(0 0 0 / 0.05), inset 0 1px 0 0 rgb(255 255 255 / 0.04)",
      },
    },
  },
  plugins: [],
};
