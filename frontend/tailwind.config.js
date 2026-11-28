/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      colors: {
        navy: {
          950: "#071526",
          900: "#0B1F3A",
          800: "#132A4A",
          700: "#1C3A63",
        },
        mint: {
          500: "#1F8A70",
          400: "#2AAB8B",
          100: "#E6F6F1",
        },
      },
      fontFamily: {
        sans: ["Source Sans 3", "Segoe UI", "sans-serif"],
      },
      boxShadow: {
        card: "0 8px 24px rgba(11, 31, 58, 0.06)",
      },
    },
  },
  plugins: [],
};
