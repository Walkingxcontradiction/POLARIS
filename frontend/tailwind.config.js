/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      fontFamily: {
        display: ['"Inter"', "ui-sans-serif", "system-ui", "sans-serif"],
        sans: ['"Inter"', "ui-sans-serif", "system-ui", "sans-serif"],
        mono: ['"IBM Plex Mono"', "ui-monospace", "SFMono-Regular", "monospace"],
      },
      colors: {
        // Dark "digital twin" palette: `paper` is the glass card surface and
        // `ink` is the light text that sits on it.
        paper: { DEFAULT: "#0e1c2e", light: "#14263b", dark: "#0a1626" },
        ink: { DEFAULT: "#f1f6fa", soft: "#b7c5d4", mute: "#8a9db3", line: "#223750" },
        signal: { DEFAULT: "#e5534b", dark: "#f2a49d", soft: "#35191c" },
        glacier: { DEFAULT: "#56c4dc", dark: "#9bdcea", soft: "#0f3242" },
        moss: "#6bbf9f",
        ochre: "#e9ae45",
      },
      boxShadow: {
        sheet: "0 28px 60px -30px rgba(0, 0, 0, 0.92)",
      },
    },
  },
  plugins: [],
};
