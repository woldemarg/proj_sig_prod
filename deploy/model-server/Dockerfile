# The two images of the model server, linux/arm64 or linux/amd64. Each build downloads its model at the revision of
# deploy/compose/models.json (tests/test_model_server.py compares them), so a running container needs no internet.

FROM nvcr.io/nvidia/vllm:26.10-py3 AS embed
RUN python -c "from huggingface_hub import snapshot_download as get; \
get('Qwen/Qwen3-Embedding-0.6B', revision='97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3', local_dir='/models/qwen3')"
ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 VLLM_NO_USAGE_STATS=1

FROM nvcr.io/nvidia/pytorch:26.10-py3 AS gliner
# The image's torch is NVIDIA's own build: the install must keep it, and DeBERTa needs torch.jit.script
RUN python -c "import torch; print(torch.__version__)" > /tmp/torch \
 && pip install --no-cache-dir "gliner[serve]==0.2.30" sentencepiece protobuf \
 && python -c "import torch; torch.jit.script; assert torch.__version__ == open('/tmp/torch').read().strip()"
# The library reads the encoder's configuration and tokenizer from the hub's cache, at the revision `main` names there
ENV HF_HOME=/models/hub
RUN python -c "from pathlib import Path; from huggingface_hub import snapshot_download as get; \
get('urchade/gliner_multi-v2.1', revision='443d26d654e0324125a96bebd8e796c14ff2efe6', local_dir='/models/gliner', \
    allow_patterns=['gliner_config.json', 'model.safetensors']); \
encoder = 'a0484667b22365f84929a935b5e50a51f71f159d'; \
get('microsoft/mdeberta-v3-base', revision=encoder, \
    allow_patterns=['config.json', 'spm.model', 'tokenizer_config.json']); \
refs = Path('/models/hub/hub/models--microsoft--mdeberta-v3-base/refs'); \
refs.mkdir(exist_ok=True); (refs / 'main').write_text(encoder)"
ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 RAY_USAGE_STATS_ENABLED=0
