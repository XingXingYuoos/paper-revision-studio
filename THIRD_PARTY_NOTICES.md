# Third-Party Notices & Rights Boundary Disclosure

This document records the licenses and copyright notices of third-party components bundled with Paper Revision Studio and the provenance of its stylesheet and runtime dependencies.

---

## 1. Bundled Third-Party Font Software (SIL OFL-1.1)

All five font binaries under `fonts/` were inspected directly via their embedded OpenType `name` table metadata. Under SIL Open Font License 1.1 Condition 5, these files remain licensed **exclusively under SIL OFL-1.1** (see `fonts/OFL-1.1.txt`) and are **not** relicensed under the MIT License in `LICENSE`.

| Bundled File | Family & Version | Copyright Holder | License | Reserved Font Name | Modification / Subset Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `fonts/inter-normal-100_900-11.woff2` | Inter v4.001 | Copyright 2016 The Inter Project Authors (`github.com/rsms/inter`) | SIL OFL-1.1 | None | Latin-Ext unicode-range WOFF2 web subset |
| `fonts/inter-normal-100_900-12.woff2` | Inter v4.001 | Copyright 2016 The Inter Project Authors (`github.com/rsms/inter`) | SIL OFL-1.1 | None | Basic Latin unicode-range WOFF2 web subset |
| `fonts/fragment-mono-normal-400-5.woff2` | Fragment Mono v1.011 | Copyright 2022 The Fragment-Mono Project Authors (`github.com/weiweihuanghuang/fragment-mono`) | SIL OFL-1.1 | None | Basic Latin WOFF2 web subset |
| `fonts/noto-sans-sc-var.woff2` | Noto Sans SC v2.04 | Copyright (c) 2014-2021 Adobe (`adobe.com`), with Reserved Font Name `'Source'` | SIL OFL-1.1 | `'Source'` (not used) | Modified Version: custom `fontTools` subset (~2,380 common CJK & punctuation glyphs) |
| `fonts/noto-serif-sc-var.woff2` | Noto Serif SC v2.02 | Copyright (c) 2017-2023 Adobe (`adobe.com`) | SIL OFL-1.1 | None | Modified Version: custom `fontTools` subset (~2,475 glyphs) |

> **Note on subsetted CJK fonts**: Because `noto-sans-sc-var.woff2` and `noto-serif-sc-var.woff2` are custom glyph subsets rather than full CJK font binaries, uncommon Chinese characters gracefully fall back to the visitor's OS system fonts (`PingFang SC` / system sans-serif). Maintainers who prefer full offline glyph coverage or a smaller archive may replace these two files with official full upstream Noto CJK WOFF2 builds or remove the `fonts/` directory and rely purely on system fonts.

---

## 2. Stylesheet & Runtime Dependencies

- **Independent CSS Design Tokens (`static/style.css`, v2.0.1)**: All CSS custom properties (`--prs-*`), neutral slate-paper palette, radii, and layout rules in `static/style.css` were refactored into an independent token system authored specifically for Paper Revision Studio, eliminating prior token names (`--al-*`) carried over from an unrelated private site stylesheet. No third-party CSS frameworks are bundled.
- **Python Backend (`server.py`, `overleaf_client.py`, `import_tex.py`, `examples/demo_paper/build_demo_data.py`)**: Uses **Python 3.10+ standard library only** (`0` third-party PyPI packages).
- **Frontend (`static/index.html`, `static/style.css`, `static/app.js`)**: Pure vanilla HTML5 / CSS3 / ES2020 JavaScript (`0` npm / CDN runtime dependencies).
- **Optional External Protocol (`overleaf_client.py`)**: Implements a standalone client for the public Model Context Protocol (MCP) Streamable HTTP JSON-RPC (`2025-03-26`) specification to talk to an optional user-provided Overleaf MCP server. No Overleaf proprietary code is included, and this project is not affiliated with or endorsed by Overleaf / Digital Science.
