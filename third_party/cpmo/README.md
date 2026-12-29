# CPM-o Desktop browser components

[CPM-o Desktop](https://github.com/OpenBMB/CPM-o-Desktop) is copyright 2026 Beijing ModelBest Technology Co., Ltd. The included code is distributed under [Apache-2.0](LICENSE). See the upstream [NOTICE](NOTICE) for attribution. That notice covers the full upstream application, including components outside this build.

OpenCoconut ships a browser build of these parts of the upstream repository.

- [AckQueue](https://github.com/OpenBMB/CPM-o-Desktop/blob/main/packages/core/src/plugins/o5-adapter/ack-queue.ts) controls in-flight audio units.
- [SemanticV5Codec](https://github.com/OpenBMB/CPM-o-Desktop/blob/main/packages/core/src/plugins/o5-adapter/wire-dialect.ts) translates session, media and tool events.
- [Protocol constants](https://github.com/OpenBMB/CPM-o-Desktop/blob/main/packages/protocol/src/constants.ts) define unit IDs, sample rates and queue limits.

The build strips TypeScript, exports the code for browsers and Node tests, limits the codec to full-duplex tool calling and bounds partial tool argument storage. The browser transport, microphone, playback and editor tools live in [frontend/js](../../frontend/js). The desktop shell, model services and weights are separate.

## Rebuild offline

Use Node 24.15 and a local checkout of CPM-o Desktop. The generator verifies SHA-256 digests of the three source files after normalizing line endings. Review changes to definitions, extraction ranges, dependencies and attribution before refreshing the digests.

~~~sh
node tools/bundle_cpmo.mjs /path/to/CPM-o-Desktop
node --test tests/js/cpmo.test.js
python3 tests/browser/minicpm.py
~~~

The browser test uses a synthetic microphone and an in-memory WebSocket peer. It requires Playwright and Chromium.
