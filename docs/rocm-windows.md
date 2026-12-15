# Bonus: Windows + AMD Radeon (ROCm / RDNA 4) Tuning Guide

ACE Local Studio works on NVIDIA CUDA, Apple Silicon (MLX), and AMD ROCm.
This bonus guide documents the fixes that made **Windows 11 + AMD Radeon RX 9060 XT (16GB VRAM, gfx1200) + 16GB RAM** run smoothly.

## 1. ACE Music V1 Flash (`engine_env` in `config.json`)
```json
{
  "engine_env": {
    "HIP_VISIBLE_DEVICES": "1",
    "TORCH_ROCM_AOTRITON_ENABLE_EXPERIMENTAL": "1",
    "TRITON_DEFAULT_FP_FUSION": "1",
    "ACEMUSIC_COMPILE": "0",
    "ACEMUSIC_DECODER_CONV_TILES": "8",
    "ACEMUSIC_PIN_MEMORY": "0"
  }
}
```
- **DeviceMesh shim** (`patches/acemusic_sitecustomize.py`): Enables `flash-linear-attention` Triton kernels on Windows ROCm (`DiT` 16 steps: `144.8s -> 3.06s`, ~47x speedup).
- **Tiled 7x7 `output_conv`**: Splitting `SpecDecoder.output_conv` into 8 time-axis tiles with 3px overlap drops peak VRAM from `12.85 GiB -> 2.42 GiB` with zero numerical error.
- **`ACEMUSIC_COMPILE=0`**: Avoids TorchInductor hang/OOM on Windows ROCm.
- **`ACEMUSIC_PIN_MEMORY=0`**: Prevents `os error 1455` (pagefile commit exhaustion) on 16GB RAM systems.

## 2. Demucs + Seed-VC (`seedvc_env` in `config.json`)
```json
{
  "seedvc_env": {
    "HIP_VISIBLE_DEVICES": "1"
  }
}
```
- **Shim** (`patches/seedvc_sitecustomize.py`): Fixes `torch.distributed.ReduceOp` for `audiotools`, routes `torchaudio.save` through `soundfile`, and enables opt-in `SEEDVC_DISABLE_MIOPEN=1` for Demucs.
- **BigVGAN FP16 + scoped `cudnn=False`**: Cuts BigVGAN 30s decode from `180s+ -> 6.06s` (~30x speedup).
- **RMVPE 30s chunking + `cudnn=False`**: Prevents OOM on 4-5 minute songs (`287.4s` vocal: `0.96 GiB` peak VRAM).
- **Reference audio trimming**: Auto-trims leading silence and caps reference clips at 12s to reduce DiT attention cost.
