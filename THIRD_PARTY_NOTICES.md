# Third-Party Notices

ProxyEditor is released under the Apache License 2.0 (see [LICENSE](LICENSE)). This repository includes or interoperates with the following third-party components:

1. **Three.js (`proxyeditor/engine/vendor/three.module.js`)**
   - Copyright (c) 2010-2026 three.js authors
   - License: MIT License (see `proxyeditor/engine/vendor/LICENSE.threejs`)

2. **MiniMax-H3 Base Model & Official Prompt Writing Guides**
   - Upstream repository: https://github.com/MiniMax-AI/MiniMax-H3 & https://huggingface.co/MiniMaxAI/MiniMax-H3
   - Official ComfyUI quantized weights: https://huggingface.co/Comfy-Org/MiniMax-H3
   - Note: Base model weights are not redistributed in this repository; download them directly from the official Hugging Face repository above and comply with the MiniMax-H3 license terms.

3. **ComfyUI Runtime (`comfyui_nodes/proxyeditor_early_step/`)**
   - Upstream repository: https://github.com/comfyanonymous/ComfyUI
   - The custom node plugin interfaces with ComfyUI at runtime (`comfy.samplers`, `comfy.utils`, `folder_paths`). Please follow ComfyUI's license terms when running Stage 2 inference.
