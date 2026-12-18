/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      fontFamily: {
        display: ['"IBM Plex Sans"', "ui-sans-serif", "system-ui", "sans-serif"],
        sans: ['"IBM Plex Sans"', "ui-sans-serif", "system-ui", "sans-serif"],
        mono: ['"IBM Plex Mono"', "ui-monospace", "SFMono-Regular", "monospace"],
      },
      colors: {
        // Dark "digital twin" palette: `paper` is the glass card surface and
        // `ink` is the light text that sits on it.
        paper: { DEFAULT: "#0f1829", light: "#16233a", dark: "#0a1220" },
        ink: { DEFAULT: "#e8eef7", soft: "#bcc9db", mute: "#8b9cb5", line: "#26364f" },
        signal: { DEFAULT: "#f0563a", dark: "#ff9d8b", soft: "#3a1c18" },
        glacier: { DEFAULT: "#38bdf8", dark: "#7dd3fc", soft: "#0e2c44" },
        moss: "#34d399",
        ochre: "#fbbf24",
      },
      boxShadow: {
        sheet: "0 28px 60px -30px rgba(0, 0, 0, 0.92)",
      },
    },
  },
  plugins: [],
};
