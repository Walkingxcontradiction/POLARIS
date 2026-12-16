/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      fontFamily: {
        display: ['"Fraunces"', "Georgia", "serif"],
        sans: ['"IBM Plex Sans"', "ui-sans-serif", "system-ui", "sans-serif"],
        mono: ['"IBM Plex Mono"', "ui-monospace", "SFMono-Regular", "monospace"],
      },
      colors: {
        paper: { DEFAULT: "#f3efe4", light: "#fbf9f3", dark: "#e7e1d1" },
        ink: { DEFAULT: "#16191c", soft: "#3c4045", mute: "#6f6c62", line: "#cfc7b5" },
        signal: { DEFAULT: "#cf432b", dark: "#a4321e", soft: "#f4ddd6" },
        glacier: { DEFAULT: "#1f6a85", dark: "#164c60", soft: "#dbe9ef" },
        moss: "#2e6b4a",
        ochre: "#a0620f",
      },
      boxShadow: {
        sheet: "0 28px 60px -30px rgba(0, 0, 0, 0.92)",
      },
    },
  },
  plugins: [],
};
