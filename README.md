# ProxyEditor: Learning Task-Agnostic Video Editing via Edit-Local Executable 3D Proxies

Project page for **ProxyEditor**, deployed via GitHub Pages at [yuanhong-zheng.github.io/code-guided-video-editing](https://yuanhong-zheng.github.io/code-guided-video-editing/).

## Highlights

- **Edit-Local Proxy Compiler (Stage 1):** Synthesizes minimal structural-delta 3D proxies via a plan-compile-verify-patch pipeline, cutting cost **20.2×** below full-scene reconstruction (`$5.65 → $0.28/clip`) with a `92.9%` visual verification pass rate.
- **Task-Agnostic Structural Flow Renderer (Stage 2):** Adapts open-weight INT8 MiniMax-H3 exclusively on **ProxyTemp-5K** (5,352 temporal edits) with early-step proxy conditioning (steps 1–5 of 20).
- **Zero-Shot Cross-Track Transfer on OmniEdit-Bench (690 visual tasks):** Improves H3-Open (INT8) by **+27.2%** overall (`2.62 → 3.34`), **+93.2%** on Temporal (`1.30 → 2.51`), and zero-shot **+45.8%** on Reasoning (`1.98 → 2.88`) and **+25.1%** on Reference (`2.77 → 3.47`), surpassing closed-source editors including MiniMax-H3 (Proprietary, `3.06`), Wan 3.0 (`3.02`), and Seedance 2.5 (`2.56`).

## Local Build & Verification

```bash
python3 scripts/build_page.py
python3 scripts/check_site.py
python3 scripts/serve.py
```

Pushes to `main` automatically rebuild, verify, and publish `dist/` through `.github/workflows/pages.yml`.
