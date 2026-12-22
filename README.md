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

## Model Weights

Stage 2 builds on the official quantized **MiniMax-H3** base model ([MiniMaxAI/MiniMax-H3](https://huggingface.co/MiniMaxAI/MiniMax-H3), ComfyUI INT8 release at [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3)) paired with our trained rank-32 LoRA ([zyh200727/ProxyEditor](https://huggingface.co/zyh200727/ProxyEditor)):

| Component | Official Source | ComfyUI Target Path | Size |
| --- | --- | --- | :---: |
| Base DiT (INT8) | [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3/blob/main/diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors) | `models/diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors` | 19.5 GiB |
| Text Encoder (Qwen3-VL-32B INT8) | [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3/blob/main/text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors) | `models/text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors` | 25.3 GiB |
| Video VAE (FP16) | [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3/blob/main/vae/minimax_h3_video_vae_fp16.safetensors) | `models/vae/minimax_h3_video_vae_fp16.safetensors` | 4.9 GiB |
| Audio VAE (FP32) | [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3/blob/main/vae/minimax_h3_audio_vae_fp32.safetensors) | `models/vae/minimax_h3_audio_vae_fp32.safetensors` | 0.6 GiB |
| **ProxyEditor LoRA (Ours)** | [zyh200727/ProxyEditor](https://huggingface.co/zyh200727/ProxyEditor/blob/main/proxyeditor_minimax_h3_int8_lora.safetensors) | `models/loras/proxyeditor_minimax_h3_int8_lora.safetensors` | 592 MiB |

Download all five files (plus optional official MiniMax-H3 prompt guides) directly into your ComfyUI `models/` directory:

```bash
python scripts/download_models.py --models-dir /path/to/ComfyUI/models --verify-sha256
```

## Quick Start

### 1. Environment & ComfyUI Setup

Requires Python 3.10+, `ffmpeg`/`ffprobe`, `node` (for Stage 1 JS syntax checks), headless Chromium via Playwright, and [ComfyUI](https://github.com/comfyanonymous/ComfyUI) with MiniMax-H3 support for Stage 2.

```bash
pip install -r requirements.txt
playwright install --with-deps chromium

# Install the ProxyEditor Early-Step Guider node into ComfyUI
ln -s "$(pwd)/comfyui_nodes/proxyeditor_early_step" /path/to/ComfyUI/custom_nodes/proxyeditor_early_step
```

### 2. Stage 1 — Edit-Local 3D Proxy Compiler (Test-Time)

Compiles a minimal Three.js 3D proxy strictly from `(source_video, editing_instruction)` (plus optional `--reference` image/video), verifies WebGL scope/chroma/motion/gaze guardrails, and patches deterministically. Supports `openai`, `anthropic`, and `gemini` via standard environment variables (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`).

```bash
export OPENAI_API_KEY="..."
python scripts/run_stage1.py \
  --source input.mp4 \
  --instruction "Delay the girl raising her hand by two seconds." \
  --output runs/stage1_demo \
  --provider openai --model gpt-5.2
```

### 3. Stage 2 — Structural Flow Rendering (Early-Step `k=5/20`)

With ComfyUI running (e.g. `http://127.0.0.1:8188`), enhance the MiniMax-H3 Ref2VA prompt (via `GEMINI_API_KEY`, or pass `--prompt-file` / `--skip-enhance`) and render the final video with early-step proxy conditioning (`keep_steps=5`, shifted Euler `shift=12.0/3.0`, exact 20-step `ManualSigmas`):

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

Or run Stage 1 → Prompt Enhancement → Stage 2 in one command:

```bash
python scripts/run_end2end.py \
  --source input.mp4 \
  --instruction "Delay the girl raising her hand by two seconds." \
  --output-dir runs/e2e_demo \
  --provider openai --model gpt-5.2 \
  --comfy-url http://127.0.0.1:8188
```

### 4. Offline Target-Aligned Data Curation

Our training curation pipeline (Appendix B.3) differs from test-time Stage 1 inference: Stage A compiles target-aligned 3D proxies from paired `(V_src, V_tgt, c)` (`inference=False`) for faithful geometric supervision, Stage B pairs structural prompts strictly from target-free `(V_src, P, c)` (never exposing `V_tgt`), and Stage C enforces `17n+5` framing and Union-Find hash-grouped zero-leakage train/val splits. *No training datasets or ProxyTemp-5K videos are distributed in this repository.*

```bash
python scripts/run_curation.py \
  --pairs-jsonl your_pairs.jsonl \
  --output-dir runs/curated \
  --provider openai --model gpt-5.2 \
  --workers 4
```

### 5. Evaluation

For OmniEdit-Bench evaluation (690 visual tasks across Spatial, Temporal, Reasoning, and Reference tracks, scored on a `0–5` scale with Gemini-3.1-Pro), batch-render predictions as `<task_id>.mp4` via `python scripts/run_stage2.py --input-jsonl tasks.jsonl --output-dir preds/` and run the official OmniEdit-Bench evaluator.

## Repository Structure

```text
proxyeditor/
  engine/       # Headless Playwright Three.js renderer, WebGL scope audit, 17n+5 video checks
  compiler/     # Stage 1 Edit-Local Proxy Compiler (prompts, guardrails, diff-patch controller, multi-provider VLM client)
  stage2/       # MiniMax-H3 Ref2VA structural prompt enhancer, ComfyUI workflow builder, video export
  curation/     # Offline target-aligned proxy compilation, target-free prompt pairing, hash-grouped leak-free split
comfyui_nodes/
  proxyeditor_early_step/  # ComfyUI custom nodes (ProxyEditorEarlyStepGuider & ProxyEditorSamplingAudit)
scripts/
  download_models.py       # Verified downloader for Comfy-Org/MiniMax-H3 base weights & ProxyEditor LoRA
  run_stage1.py            # Stage 1 test-time proxy compiler CLI (single clip or batch JSONL)
  run_stage2.py            # Stage 2 ComfyUI renderer CLI (single clip or batch JSONL -> <task_id>.mp4)
  run_end2end.py           # One-command Stage 1 -> Stage 2 pipeline
  run_curation.py          # Offline target-aligned curation CLI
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
