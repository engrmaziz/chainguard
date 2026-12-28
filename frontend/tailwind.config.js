/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        base: "rgb(var(--color-bg-base-rgb) / <alpha-value>)",
        elevated: "rgb(var(--color-bg-elevated-rgb) / <alpha-value>)",
        primary: "rgb(var(--color-text-primary-rgb) / <alpha-value>)",
        secondary: "rgb(var(--color-text-secondary-rgb) / <alpha-value>)",
        accent: {
          DEFAULT: "rgb(var(--color-accent-rgb) / <alpha-value>)",
          hover: "var(--color-accent-hover)",
        },
        gold: {
          DEFAULT: "rgb(var(--color-gold-rgb) / <alpha-value>)",
          hover: "var(--color-gold-hover)",
        },
        "border-default": "var(--color-border-default)",
        "border-elevated": "var(--color-border-elevated)",
      },
      fontFamily: {
        display: ["Syne", "Inter", "system-ui", "sans-serif"],
        sans: ["Inter", "system-ui", "-apple-system", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "SFMono-Regular", "monospace"],
      },
      borderRadius: {
        sm: "var(--radius-sm)",
        md: "var(--radius-md)",
        lg: "var(--radius-lg)",
      },
      boxShadow: {
        "gold-glow": "0 0 24px rgba(232, 184, 109, 0.30)",
        "accent-glow": "0 0 20px rgba(46, 230, 214, 0.22)",
        glass: "0 12px 40px rgba(0, 0, 0, 0.45)",
      },
    },
  },
  plugins: [],
};
