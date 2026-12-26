# ADR 0004: TypeScript evaluation — new Cardinal logic in Python/Rust, upstream TS studio retained

- Status: Accepted
- Date: 2026-12-26

## Context

The inherited upstream runtime already contains a TypeScript source for the optional 3D studio scene
(`for Android/web_companion/studio/*.ts`), which is bundled at vendor-build time with esbuild into
`mobile-studio.js` and loaded on demand; the rest of the WebView UI is plain JavaScript with no
framework. Cardinal 1.0 adds the Intelligence Fabric, graph and Rust core, so the question is
whether to expand TypeScript into those new areas or add it to the app runtime.

## Decision

Keep the existing upstream build-time TypeScript studio source and bundling as-is (no new runtime
TypeScript dependency, no TypeScript in the Android/Python/Chaquopy runtime). Write new Cardinal
logic in Python (fabric, graph, provider/gateway integration) and Rust (dependency-free core
primitives), validated by Python/Rust tests and shared golden vectors. Browser UI changes remain
plain JavaScript checked by `node --check`.

## Consequences

- No new toolchain or generated-code layer is introduced into the signed APK or the new fabric
  modules; vendor regeneration stays optional and isolated to the existing script.
- Preserves the upstream UI and its existing studio bundle behavior.
- New browser UI logic has no compile-time type checks; it stays thin over documented gateway APIs
  and is covered by syntax checks and Python-side boundary validation.
- Reconsider broader TypeScript adoption only if a new UI module grows complex state that cannot
  remain thin over typed boundary schemas, and record the build/APK-size impact first.
