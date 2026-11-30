/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      colors: {
        forest: {
          950: "#14281C",
          900: "#1D3A2B",
          800: "#2A4A38",
          700: "#3C5F49",
        },
        cream: {
          100: "#F4F1E8",
        },
        sage: {
          100: "#E7E4D6",
        },
        sand: {
          50: "#F6F3EA",
        },
        ink: {
          900: "#17231B",
        },
        orange: {
          500: "#F26A2E",
          600: "#D95A22",
        },
        mint: {
          400: "#8FD19E",
          700: "#1F7A45",
        },
        red: {
          500: "#D64545",
        },
      },
      fontFamily: {
        sans: ['"Inter"', "system-ui", "-apple-system", "sans-serif"],
        display: ['"Barlow Condensed"', '"Inter"', "sans-serif"],
      },
      borderRadius: {
        card: "20px",
      },
    },
  },
  plugins: [],
};
