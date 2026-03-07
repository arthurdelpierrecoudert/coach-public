import nextCoreWebVitals from "eslint-config-next/core-web-vitals"
import nextTypescript from "eslint-config-next/typescript"

const config = [
  // Next.js base + core web vitals rules
  ...nextCoreWebVitals,
  // TypeScript-specific recommended rules
  ...nextTypescript,
  // v0/shadcn code patterns: keep lint useful, not blocking
  {
    rules: {
      // These React hooks rules are too strict for event handlers / UI helpers in this MVP
      "react-hooks/purity": "off",
      "react-hooks/static-components": "off",

      // Tailwind config commonly uses require()
      "@typescript-eslint/no-require-imports": "off",

      // Fine for small config modules
      "import/no-anonymous-default-export": "off",
    },
  },
  // Ensure node_modules is always ignored (ESLint ignores it by default, but keep explicit)
  { ignores: ["node_modules/**"] },
]

export default config

