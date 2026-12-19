/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        parchment: "#FBF8F1",
        forest: "#254C3D",
        terracotta: "#B34F32",
        sage: "#E9EFE6",
        ink: "#202F28",
        "ink-muted": "#4A5A52",
        line: "#DCD6C8",
        focus: "#1F6FEB",
      },
      fontFamily: {
        display: ['"Fraunces"', "Georgia", "serif"],
        body: ['"Inter"', "system-ui", "sans-serif"],
        devanagari: ['"Noto Sans Devanagari"', '"Inter"', "system-ui", "sans-serif"],
      },
      boxShadow: {
        card: "0 1px 2px rgb(0 0 0 / 0.06), 0 4px 16px rgb(0 0 0 / 0.04)",
      },
      borderRadius: {
        card: "14px",
      },
      maxWidth: {
        content: "1240px",
      },
    },
  },
  plugins: [],
};
