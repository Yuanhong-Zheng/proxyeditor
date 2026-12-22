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
- [ ] Stage 1 Edit-Local Proxy Compiler & Stage 2 inference code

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
