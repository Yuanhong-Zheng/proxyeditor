<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="project_page/dist/assets/brand/proxyeditor-banner-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="project_page/dist/assets/brand/proxyeditor-banner-light.svg">
    <img alt="ProxyEditor" src="project_page/dist/assets/brand/proxyeditor-banner-light.svg" width="64%">
  </picture>
</p>

<p align="center">
  <a href="https://yuanhong-zheng.github.io/proxyeditor/" style="margin-right: 10px;">
    <img src="https://img.shields.io/badge/Project%20Page-ProxyEditor-176c5c" alt="Project Page">
  </a>
  <a href="https://arxiv.org/abs/2612.10888" style="margin-right: 10px;">
    <img src="https://img.shields.io/badge/arXiv-2612.10888-b31b1b.svg?logo=arXiv" alt="arXiv:2612.10888">
  </a>
  <a href="https://huggingface.co/zyh200727/ProxyEditor">
    <img src="https://img.shields.io/badge/%F0%9F%A4%97%20Models-ProxyEditor-ffd21e" alt="Hugging Face Models">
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

> **ProxyEditor** decouples open-world spatio-temporal planning from pixel synthesis via **edit-local executable 3D proxies**. A structured Stage 1 *Edit-Local Proxy Compiler* synthesizes minimal structural-delta 3D proxies at **20× lower cost** than full-scene reconstruction, while a Stage 2 structural flow renderer trained exclusively on **ProxyTemp-5K** transfers zero-shot across Reasoning, Reference, and Spatial tracks on **OmniEdit-Bench**, surpassing closed-source commercial editors.

<p align="center">
  <a href="project_page/dist/assets/teaser.pdf">
    <img src="project_page/dist/assets/teaser.webp" alt="ProxyEditor teaser overview" width="98%">
  </a>
</p>
<p align="center">
  <em>Decoupling planning from rendering via edit-local 3D proxies unlocks zero-shot video editing across unseen reasoning, reference, and spatial tracks.</em>
</p>

## Method Architecture

<p align="center">
  <img src="project_page/dist/assets/method-overview.webp" alt="ProxyEditor architecture overview" width="98%">
</p>
<p align="center">
  <em>Two-stage ProxyEditor architecture: (Stage 1) Edit-Local Proxy Compiler synthesizes minimal 3D proxies through plan–compile–verify–patch refinement; (Stage 2) Task-Agnostic Structural Flow Renderer adapts quantized open-weight MiniMax-H3 exclusively on ProxyTemp-5K and transfers zero-shot across unseen tracks.</em>
</p>

## Model Weights

| Model | Description | Download |
| --- | --- | :---: |
| **MiniMax-H3 (Base)** | Official quantized Ref2VA DiT, Qwen3-VL-32B encoder, and Video/Audio VAEs | [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3) ([Upstream](https://huggingface.co/MiniMaxAI/MiniMax-H3)) |
| **ProxyEditor LoRA (Ours)** | Trained rank-32 structural renderer adapter (`proxyeditor_minimax_h3_int8_lora.safetensors`) | [**Hugging Face**](https://huggingface.co/zyh200727/ProxyEditor) |

Download and verify all weights into your ComfyUI `models/` directory:

```bash
python scripts/download_models.py --models-dir /path/to/ComfyUI/models --verify-sha256
```

## Quick Start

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

Enhance the prompt with **Gemini-3.1-Pro** (`gemini-3.1-pro-preview`, default) and render via ComfyUI with early-step proxy conditioning (`keep_steps=5/20`; pass `--prompt-file` or `--skip-enhance` to skip enhancement):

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

Batch-render `<task_id>.mp4` predictions with `python scripts/run_stage2.py --input-jsonl tasks.jsonl --output-dir preds/` and evaluate with the official OmniEdit-Bench evaluator.

## Repository Structure

```text
proxyeditor/
  engine/       # Headless Three.js renderer, scope audit, and video checks
  compiler/     # Stage 1 Edit-Local Proxy Compiler and VLM clients
  stage2/       # Prompt enhancer, ComfyUI workflow builder, and video export
  curation/     # Offline target-aligned proxy compilation and split utilities
comfyui_nodes/
  proxyeditor_early_step/  # ComfyUI early-step guider and audit nodes
scripts/
  download_models.py       # Download MiniMax-H3 base weights and LoRA
  run_stage1.py            # Stage 1 proxy compiler CLI
  run_stage2.py            # Stage 2 ComfyUI renderer CLI
  run_end2end.py           # End-to-end Stage 1 -> Stage 2 CLI
  run_curation.py          # Offline data curation CLI
project_page/              # Static bilingual project page (GitHub Pages)
```

## Main Results on OmniEdit-Bench

Evaluated across all **690 visual tasks** on OmniEdit-Bench (Spatial `240`, Temporal `200`, Reasoning `50`, Reference `200`; `0–5` scale, Gemini-3.1-Pro). **Bold** and <u>underline</u> denote the best and second-best scores.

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

> Interactive 5-way synchronized video comparisons across all four OmniEdit-Bench tracks are available on the **[Project Page](https://yuanhong-zheng.github.io/proxyeditor/)**.

## Release Plan

- [x] Interactive bilingual project page & OmniEdit-Bench results
- [x] arXiv preprint ([arXiv:2612.10888](https://arxiv.org/abs/2612.10888))
- [x] Trained structural renderer LoRA weights on [**Hugging Face**](https://huggingface.co/zyh200727/ProxyEditor)
- [x] Stage 1 Edit-Local Proxy Compiler, Stage 2 inference, and offline data curation code

## Citation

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
