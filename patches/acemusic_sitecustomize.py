"""Optional Windows ROCm PyTorch shim for ACE Music (flash-linear-attention).

Copy to <acemusic-venv>/Lib/site-packages/sitecustomize.py.
Enables `import fla` on Windows ROCm builds where torch.distributed.DeviceMesh is absent.
"""

try:
    import torch.distributed as _dist

    if not hasattr(_dist, "DeviceMesh"):
        class _DummyDeviceMesh:
            pass

        _dist.DeviceMesh = _DummyDeviceMesh
except Exception:
    pass
