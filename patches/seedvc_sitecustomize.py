"""Optional Windows ROCm PyTorch shim for Seed-VC / Demucs.

Copy to <seedvc-venv>/Lib/site-packages/sitecustomize.py.
1. Provides torch.distributed.ReduceOp / DeviceMesh shims for audiotools.
2. Routes torchaudio.save() through soundfile.write() to avoid torchcodec DLL errors.
3. Supports opt-in MIOpen bypass via SEEDVC_DISABLE_MIOPEN=1.
"""

try:
    import os as _os
    import torch as _torch
    import torch.distributed as _dist

    if _os.environ.get("SEEDVC_DISABLE_MIOPEN", "0") == "1":
        _torch.backends.cudnn.enabled = False

    if not hasattr(_dist, "ReduceOp"):
        class _DummyReduceOp:
            SUM = 0
            AVG = 1
            PRODUCT = 2
            MIN = 3
            MAX = 4

        _dist.ReduceOp = _DummyReduceOp

    if not hasattr(_dist, "DeviceMesh"):
        class _DummyDeviceMesh:
            pass

        _dist.DeviceMesh = _DummyDeviceMesh
except Exception:
    pass

try:
    import numpy as _np
    import soundfile as _sf
    import torchaudio as _ta

    def _safe_torchaudio_save(uri, src, sample_rate, *args, **kwargs):
        arr = src.detach().cpu().float().numpy()
        if arr.ndim == 2:
            arr = arr.T
        _sf.write(str(uri), _np.clip(arr, -1.0, 1.0), int(sample_rate))

    _ta.save = _safe_torchaudio_save
except Exception:
    pass
