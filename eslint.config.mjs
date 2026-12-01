// RadarBR — lint do JavaScript (site em assets/js e Cloudflare Worker em worker/).
// Regras centrais do eslint:recommended, escritas aqui para não precisar de package.json nem node_modules.
// Versão fixada no CI (.github/workflows/ci-tests.yml):
//   npx --yes eslint@10.16.0 assets/js worker

const browser = Object.fromEntries(
  [
    "window", "document", "navigator", "location", "localStorage", "sessionStorage", "fetch", "URL",
    "URLSearchParams", "setTimeout", "clearTimeout", "setInterval", "clearInterval", "requestAnimationFrame",
    "console", "Intl", "Response", "Request", "Headers", "AbortController", "crypto", "caches", "TextEncoder",
    "TextDecoder", "Blob", "HTMLElement", "Event", "CustomEvent", "matchMedia", "history", "performance", "atob",
    "btoa", "structuredClone", "getComputedStyle", "IntersectionObserver", "ResizeObserver", "queueMicrotask",
    "alert", "confirm", "Image",
  ].map((g) => [g, "readonly"])
);

const rules = {
  // Erros de verdade
  "no-undef": "error",
  "no-unreachable": "error",
  "no-dupe-keys": "error",
  "no-dupe-else-if": "error",
  "no-duplicate-case": "error",
  "no-redeclare": "error",
  "no-fallthrough": "error",
  "no-self-assign": "error",
  "no-self-compare": "error",
  "no-cond-assign": "error",
  "no-unsafe-finally": "error",
  "no-sparse-arrays": "error",
  "no-unsafe-negation": "error",
  "use-isnan": "error",
  "valid-typeof": "error",
  "no-func-assign": "error",
  "no-import-assign": "error",
  "getter-return": "error",
  "no-async-promise-executor": "error",
  "no-loss-of-precision": "error",
  // Sujeira que costuma esconder bug
  "no-unused-vars": ["error", { args: "after-used", caughtErrors: "none" }],
  "no-empty": ["error", { allowEmptyCatch: true }],
  "no-constant-condition": ["error", { checkLoops: false }],
  "no-useless-escape": "error",
  "no-prototype-builtins": "error",
  "eqeqeq": ["error", "smart"],
};

export default [
  {
    files: ["assets/js/**/*.js"],
    languageOptions: { ecmaVersion: 2024, sourceType: "script", globals: { ...browser, L: "readonly" } },
    rules,
  },
  {
    files: ["worker/**/*.js"],
    languageOptions: { ecmaVersion: 2024, sourceType: "module", globals: browser },
    rules,
  },
];
