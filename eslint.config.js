import js from "@eslint/js";
import globals from "globals";

export default [
  { ignores: [".venv/", "instance/", "dist/", "build/"] },
  js.configs.recommended,
  { files: ["app/static/js/**/*.js"], languageOptions: { globals: globals.browser } },
  { files: ["tests/js/**/*.mjs"], languageOptions: { globals: { ...globals.node, ...globals.browser } } },
];
