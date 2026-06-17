# React + TypeScript + Vite

This app uses React + TypeScript in Vite with HMR, Biome for linting/formatting, and pnpm for package management.

Currently, two official plugins are available:

- [@vitejs/plugin-react](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react) uses [Oxc](https://oxc.rs)
- [@vitejs/plugin-react-swc](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react-swc) uses [SWC](https://swc.rs/)

## React Compiler

The React Compiler is not enabled on this template because of its impact on dev & build performances. To add it, see [this documentation](https://react.dev/learn/react-compiler/installation).

## Linting & formatting

This project uses [Biome](https://biomejs.dev/) for linting, formatting, and
import organizing (configured in `biome.json`).

- `pnpm lint` — check lint rules, formatting, and import order (no writes).
- `pnpm format` — auto-fix: apply safe lint fixes, format, and organize imports.

Package management uses [pnpm](https://pnpm.io/) — run `pnpm install` to set up.
