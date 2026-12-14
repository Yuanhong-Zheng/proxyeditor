<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="dist/assets/brand/proxyeditor-banner-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="dist/assets/brand/proxyeditor-banner-light.svg">
    <img alt="ProxyEditor" src="dist/assets/brand/proxyeditor-banner-light.svg" width="64%">
  </picture>
</p>

<p align="center">
  <a href="https://yuanhong-zheng.github.io/proxyeditor/" style="margin-right: 10px;">
    <img src="https://img.shields.io/badge/Project%20Page-ProxyEditor-176c5c" alt="Project Page">
  </a>
  <a href="https://arxiv.org/abs/2612.10888" style="margin-right: 10px;">
    <img src="https://img.shields.io/badge/arXiv-2612.10888-b31b1b.svg?logo=arXiv" alt="arXiv:2612.10888">
  </a>
  <a href="https://huggingface.co/zyh200727" style="margin-right: 10px;">
    <img src="https://img.shields.io/badge/%F0%9F%A4%97%20Models-Coming%20Soon-ffd21e" alt="Hugging Face Models Coming Soon">
  </a>
  <a href="https://www.modelscope.cn/profile/YuanhongZheng">
    <img src="https://img.shields.io/badge/ModelScope%20Models-Coming%20Soon-624aff?logo=data:image/svg+xml;base64,PD94bWwgdmVyc2lvbj0iMS4wIiBlbmNvZGluZz0iVVRGLTgiPz4KPHN2ZyB2ZXJzaW9uPSIxLjEiIHdpZHRoPSIyNCIgaGVpZ2h0PSIxNCIgdmlld0JveD0iMCAwIDI0IDE0IiB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciPgo8dGl0bGU+TW9kZWxTY29wZSBCYWRnZTwvdGl0bGU+CjxnIGZpbGw9Im5vbmUiIGZpbGwtcnVsZT0iZXZlbm9kZCI+CjxnIGZpbGw9Im5vbnplcm8iPgo8cGF0aCBkPSJtMCAyLjY2N2gyLjY2N3YyLjY2N2gtMi42Njd2LTIuNjY3em04IDIuNjY2aDIuNjY3djIuNjY3aC0yLjY2N3YtMi42Njd6IiBmaWxsPSIjMzZDRUQwIi8+CjxwYXRoIGQ9Im0wIDUuMzMzaDIuNjY3djIuNjY3aC0yLjY2N3YtMi42Njd6bTIuNjY3IDIuNjY3aDIuNjY2djIuNjY3aDIuNjY3djIuNjY2aC01LjMzM3YtNS4zMzN6bTAtOGg1LjMzM3YyLjY2N2gtMi42Njd2Mi42NjZoLTIuNjY2di01LjMzM3ptOCA4aDIuNjY3djIuNjY3aC0yLjY2N3YtMi42Njd6IiBmaWxsPSIjNjI0QUZGIi8+CjxwYXRoIGQ9Im0yNCAyLjY2N2gtMi42Njd2Mi42NjdoMi42Njd2LTIuNjY3em0tOCAyLjY2NmgtMi42Njd2Mi42NjdoMi42Njd2LTIuNjY3eiIgZmlsbD0iIzM2Q0VEMCIvPgo8cGF0aCBkPSJtMjQgNS4zMzNoLTIuNjY3djIuNjY3aDIuNjY3di0yLjY2N3ptLTIuNjY3IDIuNjY3aC0yLjY2NnYyLjY2N2gtMi42Njd2Mi42NjZoNS4zMzN2LTUuMzMzem0wLThoLTUuMzMzdjIuNjY3aDIuNjY3djIuNjY2aDIuNjY2di01LjMzM3oiIGZpbGw9IiM2MjRBRkYiLz4KPC9nPgo8L2c+Cjwvc3ZnPgo=" alt="ModelScope Models Coming Soon">
  </a>
</p>

<h1 align="center">ProxyEditor: Learning Task-Agnostic Video Editing via Edit-Local Executable 3D Proxies</h1>

<p align="center">
  <a href="https://github.com/Yuanhong-Zheng">Yuanhong Zheng</a><sup>1</sup>
</p>

<p align="center">
  <sup>1</sup>Peking University
</p>

> **ProxyEditor** decouples open-world spatio-temporal planning from pixel synthesis via **edit-local executable 3D proxies**. A structured Stage 1 *Edit-Local Proxy Compiler* synthesizes minimal structural-delta 3D proxies at **20× lower cost** than full-scene reconstruction, while a Stage 2 structural flow renderer trained exclusively on **ProxyTemp-5K** transfers zero-shot across Reasoning, Reference, and Spatial tracks on **OmniEdit-Bench**, surpassing closed-source commercial editors.

<p align="center">
  <a href="dist/assets/teaser.pdf">
    <img src="dist/assets/teaser.webp" alt="ProxyEditor teaser overview" width="98%">
  </a>
</p>
<p align="center">
  <em>Decoupling planning from rendering via edit-local 3D proxies unlocks zero-shot video editing across unseen reasoning, reference, and spatial tracks.</em>
</p>

## Method Architecture

<p align="center">
  <img src="dist/assets/method-overview.webp" alt="ProxyEditor architecture overview" width="98%">
</p>
<p align="center">
  <em>Two-stage ProxyEditor architecture: (Stage 1) Edit-Local Proxy Compiler synthesizes minimal 3D proxies through plan–compile–verify–patch refinement; (Stage 2) Task-Agnostic Structural Flow Renderer adapts quantized open-weight MiniMax-H3 exclusively on ProxyTemp-5K and transfers zero-shot across unseen tracks.</em>
</p>

## Main Results on OmniEdit-Bench

Evaluated across all **690 visual tasks** on OmniEdit-Bench (Spatial `240`, Temporal `200`, Reasoning `50`, Reference `200`; `0–5` scale, Gemini-3.1-Pro). **Bold** and <u>underline</u> denote the best and second-best scores.

| Method | Overall | Spatial | Temporal | Reasoning | Reference |
| :--- | :---: | :---: | :---: | :---: | :---: |
| *Closed-Source End-to-End Editors* | | | | | |
| Grok Imagine | 1.22 | 2.59 | 0.75 | 0.90 | 0.66 |
| Runway Aleph | 1.33 | 2.71 | 0.83 | 1.02 | 0.76 |
| Seedance 2.0 | 1.87 | 2.85 | 1.26 | 1.49 | – |
| Wan2.7-Edit | 2.12 | 3.49 | 1.45 | 1.23 | 2.32 |
| Kling 4.0 | 2.39 | 3.44 | 1.06 | 1.46 | 2.71 |
| Seedance 2.5 | 2.56 | 3.72 | 1.31 | 1.60 | 2.63 |
| Wan 3.0 | 3.02 | **4.09** | 2.09 | 1.67 | 3.00 |
| H3-Proprietary | <u>3.06</u> | 3.94 | 2.00 | <u>2.50</u> | <u>3.37</u> |
| *Open-Source End-to-End Editors* | | | | | |
| VideoCoF | 0.91 | 1.28 | 0.58 | 0.45 | – |
| Kiwi-Edit | 1.45 | 2.15 | 0.82 | 0.66 | 1.39 |
| JoyAI-Video-Edit 1.1 | 2.03 | 3.02 | 0.85 | 1.36 | 2.57 |
| *2D Keyframe-Proxy Editors* | | | | | |
| NovaEdit | 1.18 | 1.63 | 0.58 | 0.70 | 1.37 |
| AVE (H3-Open) | 2.90 | 3.52 | <u>2.28</u> | 1.98 | 3.01 |
| *Open-Weight Backbone (Quantized MiniMax-H3)* | | | | | |
| H3-Open (Quantized) | 2.62 | 3.76 | 1.30 | 1.98 | 2.77 |
| **ProxyEditor (Ours)** | **3.34** | <u>4.03</u> | **2.51** | **2.88** | **3.47** |

## Sample-Efficiency Scaling & Controlled Ablations

<p align="center">
  <img src="dist/assets/scaling.webp" alt="Sample-efficiency scaling curves" width="96%">
</p>
<p align="center">
  <em>With only 1,008 temporal clips (1k), ProxyEditor reaches 3.23 overall—already surpassing full-data (5.3k) No-Proxy LoRA (3.03) across Temporal, zero-shot Reasoning, and zero-shot Reference (>5.3× sample efficiency).</em>
</p>

| Setting | Overall | Spatial | Temporal | Reasoning | Reference | $/Clip |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| H3-Open (Unadapted, No Proxy) | 2.62 | 3.76 | 1.30 | 1.98 | 2.77 | $0.00 |
| H3-Open + Proxy (Training-Free) | 2.77 | 3.66 | 1.92 | 1.98 | 3.07 | $0.28 |
| No-Proxy LoRA (ProxyTemp-5K) | 3.03 | 3.95 | 2.12 | 2.18 | 3.04 | $0.00 |
| Full-Scene 3D Proxy (Unconstrained) | 3.37 | 4.07 | 2.60 | 2.33 | 3.58 | $5.65 |
| **ProxyEditor (Edit-Local Proxy + LoRA, Ours)** | **3.34** | **4.03** | **2.51** | **2.88** | **3.47** | **$0.28** |

> Interactive 5-way synchronized video comparisons across all four OmniEdit-Bench tracks are available on the **[Project Page](https://yuanhong-zheng.github.io/proxyeditor/)**.

## Release Plan

- [x] Interactive bilingual project page & OmniEdit-Bench results
- [x] arXiv preprint ([arXiv:2612.10888](https://arxiv.org/abs/2612.10888))
- [ ] Trained structural renderer LoRA weights on **Hugging Face** & **ModelScope**
- [ ] Stage 1 Edit-Local Proxy Compiler & Stage 2 inference code

## Citation

```bibtex
@article{zheng2026proxyeditor,
  title         = {ProxyEditor: Learning Task-Agnostic Video Editing via Edit-Local Executable 3D Proxies},
  author        = {Zheng, Yuanhong},
  journal       = {arXiv preprint arXiv:2612.10888},
  year          = {2026},
  eprint        = {2612.10888},
  archivePrefix = {arXiv},
  primaryClass  = {cs.CV},
  url           = {https://arxiv.org/abs/2612.10888}
}
```
