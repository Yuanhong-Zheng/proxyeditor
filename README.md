<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="project_page/dist/assets/brand/proxyeditor-banner-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="project_page/dist/assets/brand/proxyeditor-banner-light.svg">
    <img alt="ProxyEditor" src="project_page/dist/assets/brand/proxyeditor-banner-light.svg" width="64%">
  </picture>
</p>

<p align="center">
  <a href="https://yuanhong-zheng.github.io/proxyeditor/" style="margin-right: 8px;">
    <img src="https://img.shields.io/badge/🏠%20Project%20Page-ProxyEditor-176c5c" alt="Project Page">
  </a>
  <a href="https://arxiv.org/abs/2612.10888" style="margin-right: 8px;">
    <img src="https://img.shields.io/badge/arXiv-2612.10888-b31b1b.svg?logo=arXiv" alt="arXiv:2612.10888">
  </a>
  <a href="https://huggingface.co/zyh200727/ProxyEditor" style="margin-right: 8px;">
    <img src="https://img.shields.io/badge/🤗%20Models-ProxyEditor-ffd21e" alt="Hugging Face Models">
  </a>
  <a href="LICENSE">
    <img src="https://img.shields.io/badge/License-Apache%202.0-blue.svg" alt="Apache-2.0 License">
  </a>
</p>

<h1 align="center">ProxyEditor: Learning Task-Agnostic Video Editing via Edit-Local Executable 3D Proxies</h1>

<p align="center">
  <a href="https://github.com/Yuanhong-Zheng">Yuanhong Zheng</a><sup>1,2,*</sup>,
  Boyang Xia<sup>2,*,♠</sup>,
  Rui Wang<sup>2,*</sup>,
  Ruichuan An<sup>1</sup>,
  Jungang Li<sup>3</sup>,<br>
  Shujie Li<sup>2,4</sup>,
  Yifan Zhang<sup>5</sup>,
  Siyi Qian<sup>1</sup>,
  Yuanxing Zhang<sup>2,♠</sup>,
  Wentao Zhang<sup>1,†</sup>
</p>

<p align="center">
  <sup>1</sup>PKU &nbsp;&nbsp; <sup>2</sup>Kling AI Research &nbsp;&nbsp; <sup>3</sup>HKUST (GZ) &nbsp;&nbsp; <sup>4</sup>HKU &nbsp;&nbsp; <sup>5</sup>CASIA<br>
  <sub><sup>*</sup>Equal Contribution &nbsp;&nbsp; <sup>♠</sup>Project Lead &nbsp;&nbsp; <sup>†</sup>Corresponding Author</sub>
</p>

> **ProxyEditor** decouples open-world spatio-temporal planning from pixel synthesis via **edit-local executable 3D proxies**. Trained exclusively on single-track temporal edits (**ProxyTemp-5K**), a single rank-32 LoRA transfers **zero-shot** across Reasoning, Reference, and Spatial tracks on **OmniEdit-Bench**, surpassing closed-source commercial editors.

<p align="center">
  <a href="project_page/dist/assets/teaser.pdf">
    <img src="project_page/dist/assets/teaser.webp" alt="ProxyEditor teaser overview" width="98%">
  </a>
</p>
<p align="center">
  <em>Decoupling planning from rendering via edit-local 3D proxies unlocks zero-shot video editing across unseen reasoning, reference, and spatial tracks.</em>
</p>

## 📜 News

- **[2026/12]** 🔥 **Code & Weights Released!** Stage 1 Edit-Local Proxy Compiler, Stage 2 inference, offline curation pipeline, and trained LoRA weights are now open-sourced.
- **[2026/12]** 🔥 **Paper & Project Page Live!** Preprint and interactive 5-way OmniEdit-Bench comparisons are now available.

## 💡 Motivation

End-to-end video editors entangle open-world spatio-temporal planning with pixel-level synthesis—demanding costly paired data for every edit type while still struggling with temporal timing, physical causality, and fine-grained reference control. Existing proxy approaches either rely on sparse 2D keyframes that miss continuous 3D motion and occlusion, or reconstruct the entire scene in 3D at high cost and with severe background leakage.

**ProxyEditor** resolves this tension by compiling only the **edit-local structural delta** into an executable 3D proxy over a neutral backdrop. By decoupling *what changes* (solved in verifiable 3D code) from *how it looks* (rendered from the source video), diverse spatial, temporal, reasoning, and reference edits unify into a single task-agnostic structural rendering interface that transfers zero-shot from single-track temporal supervision alone.

## ✨ Highlights

- 🧊 **Edit-Local 3D Proxies (20× Lower Cost):** Compiles only the edited subjects, interaction partners, and landmarks into minimal Three.js 3D proxies over a neutral backdrop—avoiding costly full-scene reconstruction while eliminating background leakage.
- 🌍 **Zero-Shot Cross-Track Transfer:** Trained solely on single-track temporal edits (**ProxyTemp-5K**, 5.3k clips, 1 epoch), the renderer transfers zero-shot to unseen **Spatial**, **Reasoning**, and **Reference** editing tracks as well as external benchmarks (PhyCoVE & CoVEBench).
- 🔌 **Modular Harness & Backbone:** Works out-of-the-box across coding-agent planners (**Kimi K3.1 Pro** via Codex CLI, zero-retraining swap to **Claude Opus 5.5** via Claude Code CLI) and video backbones (**MiniMax-H3**, **Wan2.2-VACE**).

## 🧩 Method Architecture

<p align="center">
  <img src="project_page/dist/assets/method-overview.webp" alt="ProxyEditor architecture overview" width="98%">
</p>
<p align="center">
  <em>Two-stage architecture: (Stage 1) Edit-Local Proxy Compiler synthesizes minimal 3D proxies via plan–compile–verify–patch refinement; (Stage 2) Task-Agnostic Structural Flow Renderer adapts quantized MiniMax-H3 with early-step conditioning (<code>keep_steps=5</code>).</em>
</p>

## 🎞️ Qualitative Examples

Click any preview to watch the edited video or its 3D proxy. Visit the **[Project Page](https://yuanhong-zheng.github.io/proxyeditor/#results)** for full 5-way synchronized comparisons across all 12 curated cases.

| Temporal *(In-Domain)* | Reasoning *(Zero-Shot)* | Reference *(Zero-Shot)* | Spatial *(Zero-Shot)* |
| :---: | :---: | :---: | :---: |
| [![Delayed hand raise](project_page/dist/assets/cases/te-delay/proxyeditor.jpg)](https://yuanhong-zheng.github.io/proxyeditor/assets/cases/te-delay/proxyeditor.mp4) | [![Tying two physical knots](project_page/dist/assets/cases/re-knots/proxyeditor.jpg)](https://yuanhong-zheng.github.io/proxyeditor/assets/cases/re-knots/proxyeditor.mp4) | [![Reshaping Unisphere into cube](project_page/dist/assets/cases/ref-cube/proxyeditor.jpg)](https://yuanhong-zheng.github.io/proxyeditor/assets/cases/ref-cube/proxyeditor.mp4) | [![Subject-local pencil sketch](project_page/dist/assets/cases/sp-sketch/proxyeditor.jpg)](https://yuanhong-zheng.github.io/proxyeditor/assets/cases/sp-sketch/proxyeditor.mp4) |
| Delay hand raise & answer | Tie two knots in the rope | Reshape sphere into steel cube | Sketch style on person only |
| [▶ Video](https://yuanhong-zheng.github.io/proxyeditor/assets/cases/te-delay/proxyeditor.mp4) · [🧊 Proxy](https://yuanhong-zheng.github.io/proxyeditor/assets/cases/te-delay/proxy.mp4) | [▶ Video](https://yuanhong-zheng.github.io/proxyeditor/assets/cases/re-knots/proxyeditor.mp4) · [🧊 Proxy](https://yuanhong-zheng.github.io/proxyeditor/assets/cases/re-knots/proxy.mp4) | [▶ Video](https://yuanhong-zheng.github.io/proxyeditor/assets/cases/ref-cube/proxyeditor.mp4) · [🧊 Proxy](https://yuanhong-zheng.github.io/proxyeditor/assets/cases/ref-cube/proxy.mp4) | [▶ Video](https://yuanhong-zheng.github.io/proxyeditor/assets/cases/sp-sketch/proxyeditor.mp4) · [🧊 Proxy](https://yuanhong-zheng.github.io/proxyeditor/assets/cases/sp-sketch/proxy.mp4) |

<p align="center">
  <img src="project_page/dist/assets/qualitative.webp" alt="Qualitative comparisons across Temporal, Spatial, Reference, and Reasoning tracks on OmniEdit-Bench" width="98%">
</p>
<p align="center">
  <em>Qualitative comparisons across Temporal (in-domain) and unseen zero-shot Spatial, Reference, and Reasoning edits on OmniEdit-Bench.</em>
</p>

## 🚀 Main Results & Scaling

Evaluated across all **690 visual tasks** on [OmniEdit-Bench](https://huggingface.co/datasets/OmniEdit-Bench/OmniEdit-Bench) (Spatial `240`, Temporal `200`, Reasoning `50`, Reference `200`; `0–5` scale, Gemini-3.1-Pro). **Bold** and <u>underline</u> denote the best and second-best scores.

<table>
  <thead>
    <tr>
      <th align="left">Method</th>
      <th align="center">Overall</th>
      <th align="center">Spatial</th>
      <th align="center">Temporal</th>
      <th align="center">Reasoning</th>
      <th align="center">Reference</th>
    </tr>
  </thead>
  <tbody>
    <tr><td colspan="6" align="center"><em>Closed-Source End-to-End Editors</em></td></tr>
    <tr><td align="left">Grok Imagine</td><td align="center">1.22</td><td align="center">2.59</td><td align="center">0.75</td><td align="center">0.90</td><td align="center">0.66</td></tr>
    <tr><td align="left">Runway Aleph</td><td align="center">1.33</td><td align="center">2.71</td><td align="center">0.83</td><td align="center">1.02</td><td align="center">0.76</td></tr>
    <tr><td align="left">Seedance 2.0</td><td align="center">1.87</td><td align="center">2.85</td><td align="center">1.26</td><td align="center">1.49</td><td align="center">–</td></tr>
    <tr><td align="left">Wan2.7-Edit</td><td align="center">2.12</td><td align="center">3.49</td><td align="center">1.45</td><td align="center">1.23</td><td align="center">2.32</td></tr>
    <tr><td align="left">Kling 4.0</td><td align="center">2.39</td><td align="center">3.44</td><td align="center">1.06</td><td align="center">1.46</td><td align="center">2.71</td></tr>
    <tr><td align="left">Seedance 2.5</td><td align="center">2.56</td><td align="center">3.72</td><td align="center">1.31</td><td align="center">1.60</td><td align="center">2.63</td></tr>
    <tr><td align="left">Wan 3.0</td><td align="center">3.02</td><td align="center"><strong>4.09</strong></td><td align="center">2.09</td><td align="center">1.67</td><td align="center">3.00</td></tr>
    <tr><td align="left">H3-Proprietary</td><td align="center"><u>3.06</u></td><td align="center">3.94</td><td align="center">2.00</td><td align="center"><u>2.50</u></td><td align="center"><u>3.37</u></td></tr>
    <tr><td colspan="6" align="center"><em>Open-Source End-to-End Editors</em></td></tr>
    <tr><td align="left">VideoCoF</td><td align="center">0.91</td><td align="center">1.28</td><td align="center">0.58</td><td align="center">0.45</td><td align="center">–</td></tr>
    <tr><td align="left">Kiwi-Edit</td><td align="center">1.45</td><td align="center">2.15</td><td align="center">0.82</td><td align="center">0.66</td><td align="center">1.39</td></tr>
    <tr><td align="left">JoyAI-Video-Edit 1.1</td><td align="center">2.03</td><td align="center">3.02</td><td align="center">0.85</td><td align="center">1.36</td><td align="center">2.57</td></tr>
    <tr><td colspan="6" align="center"><em>2D Keyframe-Proxy Editors</em></td></tr>
    <tr><td align="left">NovaEdit</td><td align="center">1.18</td><td align="center">1.63</td><td align="center">0.58</td><td align="center">0.70</td><td align="center">1.37</td></tr>
    <tr><td align="left">AVE (H3-Open)</td><td align="center">2.90</td><td align="center">3.52</td><td align="center"><u>2.28</u></td><td align="center">1.98</td><td align="center">3.01</td></tr>
    <tr><td colspan="6" align="center"><em>Open-Weight Backbone (Quantized MiniMax-H3)</em></td></tr>
    <tr><td align="left">H3-Open (Quantized)</td><td align="center">2.62</td><td align="center">3.76</td><td align="center">1.30</td><td align="center">1.98</td><td align="center">2.77</td></tr>
    <tr><td align="left"><strong>ProxyEditor (Ours)</strong></td><td align="center"><strong>3.34</strong></td><td align="center"><u>4.03</u></td><td align="center"><strong>2.51</strong></td><td align="center"><strong>2.88</strong></td><td align="center"><strong>3.47</strong></td></tr>
  </tbody>
</table>

<p align="center">
  <img src="project_page/dist/assets/scaling.webp" alt="Sample-efficiency scaling curves on Temporal, zero-shot Reasoning, and zero-shot Reference tracks" width="96%">
</p>
<p align="center">
  <em><strong>&gt;5.3× Sample Efficiency:</strong> Trained on only 1,008 temporal clips (1k), ProxyEditor (3.23) already surpasses full-data (5.3k) No-Proxy LoRA (3.03) across Temporal, zero-shot Reasoning, and zero-shot Reference tracks.</em>
</p>

## 📦 Model Weights

| Model | Description | Download |
| --- | --- | :---: |
| **MiniMax-H3 (Base)** | Official quantized Ref2VA DiT, Qwen3-VL-32B encoder, and Video/Audio VAEs | [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3) ([Upstream](https://huggingface.co/MiniMaxAI/MiniMax-H3)) |
| **ProxyEditor LoRA (Ours)** | Trained rank-32 structural renderer adapter (`proxyeditor_minimax_h3_int8_lora.safetensors`) | [**Hugging Face**](https://huggingface.co/zyh200727/ProxyEditor) |

Download and verify all weights into your ComfyUI `models/` directory:

```bash
python scripts/download_models.py --models-dir /path/to/ComfyUI/models --verify-sha256
```

## 🛠️ Quick Start

### 1. Installation

Requires Python 3.10+, `ffmpeg`, `node`, Playwright Chromium, [Codex CLI](https://github.com/openai/codex) or [Claude Code CLI](https://docs.anthropic.com/en/docs/claude-code) (Stage 1), and [ComfyUI](https://github.com/comfyanonymous/ComfyUI) with MiniMax-H3 support (Stage 2).

```bash
pip install -r requirements.txt
playwright install --with-deps chromium
ln -s "$(pwd)/comfyui_nodes/proxyeditor_early_step" /path/to/ComfyUI/custom_nodes/proxyeditor_early_step
```

### 2. Stage 1 — Edit-Local 3D Proxy Compiler

Uses **Codex CLI** (`--runtime codex`) or **Claude Code CLI** (`--runtime claude-code`) as the agent runtime (any compatible multimodal coding model works via `--model`; recommended paper settings: **Kimi K3.1 Pro** default, **Claude Opus 5.5** zero-retraining swap; add `--reference` for reference-guided edits):

```bash
# Paper default: Codex CLI + Kimi K3.1 Pro (OpenAI-compatible Responses endpoint)
export OPENAI_API_KEY="..."
export OPENAI_BASE_URL="..."
python scripts/run_stage1.py \
  --source input.mp4 \
  --instruction "Delay the girl raising her hand by two seconds." \
  --output runs/stage1_demo \
  --runtime codex --model kimi-k3.1-pro

# Zero-retraining alternative: Claude Code CLI + Claude Opus 5.5
export ANTHROPIC_API_KEY="..."
python scripts/run_stage1.py \
  --source input.mp4 \
  --instruction "Delay the girl raising her hand by two seconds." \
  --output runs/stage1_demo \
  --runtime claude-code --model claude-opus-5-5
```

### 3. Stage 2 — Structural Flow Rendering

Enhance the prompt with **Gemini-3.1-Pro** (`gemini-3.1-pro-preview`, default) and render via ComfyUI with early-step proxy conditioning (`keep_steps=5`; pass `--prompt-file` or `--skip-enhance` to skip enhancement):

```bash
export GEMINI_API_KEY="..."
python scripts/run_stage2.py \
  --source input.mp4 \
  --proxy runs/stage1_demo/cases/case_0001/attempt_01/review_01/candidate.mp4 \
  --plan-json runs/stage1_demo/cases/case_0001/attempt_01/scene/edit_plan.json \
  --instruction "Delay the girl raising her hand by two seconds." \
  --output runs/stage2_demo/edited.mp4 \
  --comfy-url http://127.0.0.1:8188
```

Or run Stage 1 and Stage 2 together:

```bash
python scripts/run_end2end.py \
  --source input.mp4 \
  --instruction "Delay the girl raising her hand by two seconds." \
  --output-dir runs/e2e_demo \
  --runtime codex --model kimi-k3.1-pro \
  --comfy-url http://127.0.0.1:8188
```

### 4. Offline Data Curation

Generate target-aligned 3D proxies (**Codex CLI + Kimi K3.1 Pro**), target-free structural prompts (**Gemini-3.1-Pro**), and leak-free train/val splits from your own paired `(source, target, instruction)` videos (*no training data is included*):

```bash
python scripts/run_curation.py \
  --pairs-jsonl your_pairs.jsonl \
  --output-dir runs/curated \
  --runtime codex --model kimi-k3.1-pro \
  --workers 4
```

### 5. Evaluation

Batch-render `<task_id>.mp4` predictions with `python scripts/run_stage2.py --input-jsonl tasks.jsonl --output-dir preds/` and evaluate with the official [OmniEdit-Bench](https://huggingface.co/datasets/OmniEdit-Bench/OmniEdit-Bench) evaluator ([Project Page](https://omniedit-bench.github.io) · [Paper](https://arxiv.org/abs/2608.05049)).

## ✒️ Citation

If **ProxyEditor** is helpful for your research, please consider giving us a **star** ⭐ and **citing** 📝 our work:

```bibtex
@article{zheng2026proxyeditor,
  title         = {ProxyEditor: Learning Task-Agnostic Video Editing via Edit-Local Executable 3D Proxies},
  author        = {Zheng, Yuanhong and Xia, Boyang and Wang, Rui and An, Ruichuan and Li, Jungang and Li, Shujie and Zhang, Yifan and Qian, Siyi and Zhang, Yuanxing and Zhang, Wentao},
  journal       = {arXiv preprint arXiv:2612.10888},
  year          = {2026},
  eprint        = {2612.10888},
  archivePrefix = {arXiv},
  primaryClass  = {cs.CV},
  url           = {https://arxiv.org/abs/2612.10888}
}
```

## 📄 License

ProxyEditor code is released under the [Apache License 2.0](LICENSE). Please see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for upstream model and library notices (Three.js, MiniMax-H3, and ComfyUI).
