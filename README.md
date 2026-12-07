# ProxyEditor: Learning Task-Agnostic Video Editing via Edit-Local Executable 3D Proxies

<p align="center">
  <a href="https://yuanhong-zheng.github.io/code-guided-video-editing/"><img src="https://img.shields.io/badge/Project_Page-Live-176c5c?style=for-the-badge" alt="Project Page"></a>
  <a href="#links--checkpoints"><img src="https://img.shields.io/badge/arXiv-Coming_Soon-b31b1b?style=for-the-badge" alt="arXiv Coming Soon"></a>
  <a href="#links--checkpoints"><img src="https://img.shields.io/badge/Hugging_Face-Coming_Soon-ff9d00?style=for-the-badge&logo=huggingface&logoColor=white" alt="Hugging Face Coming Soon"></a>
  <a href="#links--checkpoints"><img src="https://img.shields.io/badge/ModelScope-Coming_Soon-624aff?style=for-the-badge" alt="ModelScope Coming Soon"></a>
</p>

**Author:** [Yuanhong Zheng](https://github.com/Yuanhong-Zheng) (Peking University)

<p align="center">
  <img src="dist/assets/method-overview.webp" alt="ProxyEditor Architecture Overview" width="100%">
</p>

## Links & Checkpoints

| Resource | Link | Status |
| :--- | :--- | :--- |
| **Project Page** | [https://yuanhong-zheng.github.io/code-guided-video-editing/](https://yuanhong-zheng.github.io/code-guided-video-editing/) | Live |
| **arXiv Paper** | Coming soon ([Preprint PDF](https://yuanhong-zheng.github.io/code-guided-video-editing/assets/paper.pdf)) | Coming soon |
| **Hugging Face (Weights & Adapter)** | Coming soon *(model weights will be uploaded here)* | Coming soon |
| **ModelScope (Weights & Adapter)** | Coming soon *(model weights will be uploaded here)* | Coming soon |

## Overview

**ProxyEditor** decouples open-world spatio-temporal planning from photorealistic pixel synthesis via **edit-local executable 3D proxies**:

- **Stage 1 — Edit-Local Proxy Compiler:** Rather than reconstructing the entire static background, a plan–compile–verify–patch coding pipeline instantiates only the structural delta (edited actors, timing, motion trajectories, physical contacts, and target geometry), cutting proxy synthesis cost **20.2×** below full-scene reconstruction (`$5.65 → $0.28 / clip`) with a `92.9%` visual verification pass rate.
- **Stage 2 — Task-Agnostic Structural Flow Renderer:** A lightweight rank-32 LoRA adapter on quantized open-weight **MiniMax-H3** is trained exclusively on **ProxyTemp-5K** (`5,352` temporal edits) with early-step proxy conditioning (`steps 1–5 / 20`) and continuous source conditioning (`steps 1–20`).
- **Zero-Shot Cross-Track Transfer on OmniEdit-Bench (`690` visual tasks):** Improves quantized `H3-Open` by **+27.2%** overall (`2.62 → 3.34`), **+93.2%** on in-domain Temporal (`1.30 → 2.51`), and zero-shot **+45.8%** on Reasoning (`1.98 → 2.88`) and **+25.1%** on Reference (`2.77 → 3.47`), outperforming frontier closed-source commercial editors including `H3-Proprietary` (`3.06`), `Wan 3.0` (`3.02`), and `Seedance 2.5` (`2.56`).

## OmniEdit-Bench Summary (0–5 Scale, Gemini-3.1-Pro)

| Method | Overall | Spatial | Temporal | Reasoning | Reference |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Seedance 2.5 | 2.56 | 3.72 | 1.31 | 1.60 | 2.63 |
| Wan 3.0 | 3.02 | **4.09** | <u>2.09</u> | 1.67 | 3.00 |
| H3-Proprietary | <u>3.06</u> | 3.94 | 2.00 | <u>2.50</u> | <u>3.37</u> |
| JoyAI-Video-Edit 1.1 | 2.03 | 3.02 | 0.85 | 1.36 | 2.57 |
| H3-Open (Quantized) | 2.62 | 3.76 | 1.30 | 1.98 | 2.77 |
| **ProxyEditor (Ours)** | **3.34** | <u>4.03</u> | **2.51** | **2.88** | **3.47** |

## Release Plan

- [x] Interactive bilingual project page & 5-way OmniEdit-Bench comparisons
- [ ] arXiv preprint link
- [ ] Trained structural renderer LoRA weights on **Hugging Face** & **ModelScope**
- [ ] Stage 1 Edit-Local Proxy Compiler & Stage 2 inference code
- [ ] ProxyTemp-5K dataset metadata

## Citation

```bibtex
@article{zheng2026proxyeditor,
  title   = {ProxyEditor: Learning Task-Agnostic Video Editing via Edit-Local Executable 3D Proxies},
  author  = {Zheng, Yuanhong},
  journal = {arXiv preprint},
  year    = {2026}
}
```
