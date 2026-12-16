/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["Inter", "ui-sans-serif", "system-ui", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "SFMono-Regular", "monospace"],
      },
      colors: {
        command: {
          950: "#070b14",
          900: "#0b1220",
          850: "#0f172a",
          800: "#131c31",
          700: "#1e293b",
        },
      },
    },
  },
  plugins: [],
};
