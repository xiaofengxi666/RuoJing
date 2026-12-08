"""Optional LPIPS perceptual distance for matched controlled captures.

LPIPS needs PyTorch and a small pretrained network. Both are optional: the
runtime never installs anything and never triggers a weight download. If torch,
the `lpips` package, or the cached weights are missing, callers get
``{"available": false, "reason": ...}`` and fall back to SSIM / pixel deltas.

Run ``python -m ruojing.visual_lpips --setup`` once, online, to fetch the
weights into the local torch hub cache. After that the score is computed
offline, on CPU by default, as one more objective number beside ``ssim_luma``.
It is a distance, not an aesthetic verdict.
"""
import io
import sys
from importlib.metadata import version
from pathlib import Path
from threading import Lock

MAX_SIDE = 512  # Bound the perceptual network's input; LPIPS is scale sensitive but we only need a stable number.
_MODEL = None  # Cached (net, torch) once loaded; never recreated per call.
_MODEL_LOCK = Lock()


def _backbone_path(torch) -> Path:
    # torchvision's AlexNet IMAGENET1K_V1 checkpoint, used by LPIPS 0.1.
    return Path(torch.hub.get_dir()) / "checkpoints" / "alexnet-owt-7be5be79.pth"


def availability() -> dict:
    """Report whether LPIPS can run right now without any network access."""
    try:
        import torch
    except Exception as error:
        return {"available": False, "reason": f"未安装 PyTorch：{type(error).__name__}"}
    try:
        import lpips  # noqa: F401
    except Exception as error:
        return {"available": False, "reason": f"未安装 lpips 包：{type(error).__name__}"}
    if not _backbone_path(torch).is_file():
        return {"available": False, "reason": "LPIPS 权重未缓存；请先运行 python -m ruojing.visual_lpips --setup 下载"}
    return {"available": True}


def _load_model():
    global _MODEL
    with _MODEL_LOCK:
        if _MODEL is not None:
            return _MODEL
        import lpips
        import torch
        weights = torch.load(_backbone_path(torch), map_location="cpu", weights_only=True)
        # LPIPS loads its calibrated linear layers from the installed package.
        # pnet_rand prevents torchvision from fetching the backbone. Each LPIPS slice
        # keeps the original AlexNet feature indices, e.g. slice2.3.weight -> features.3.weight.
        net = lpips.LPIPS(net="alex", pnet_rand=True, verbose=False)
        features = {name: weights["features." + name.split(".", 1)[1]] for name in net.net.state_dict()}
        net.net.load_state_dict(features)
        net.eval()
        _MODEL = (net, torch)
        return _MODEL


def _tensor(torch, data: bytes):
    from PIL import Image, ImageOps
    with Image.open(io.BytesIO(data)) as original:
        rgba = ImageOps.exif_transpose(original).convert("RGBA")
        background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        rgb = Image.alpha_composite(background, rgba).convert("RGB")
        rgb.thumbnail((MAX_SIDE, MAX_SIDE))
        width, height = rgb.size
        raw = rgb.tobytes()
    array = torch.frombuffer(bytearray(raw), dtype=torch.uint8).float().div_(255.0)
    # HWC -> CHW -> NCHW, mapped to LPIPS' expected [-1, 1] range.
    chw = array.view(height, width, 3).permute(2, 0, 1).mul_(2.0).sub_(1.0)
    return chw.unsqueeze(0), (width, height)


def score(model, before: bytes, current: bytes) -> dict:
    """Perceptual distance for two already-decoded images; `model` is `_load_model()`'s result or a test double."""
    net, torch = model
    with torch.no_grad():
        first, size_a = _tensor(torch, before)
        second, size_b = _tensor(torch, current)
        if size_a != size_b:
            return {"available": False, "reason": "两图缩放后尺寸不同，无法计算 LPIPS"}
        value = float(net(first, second).flatten()[0].item())
    return {"available": True, "distance": round(value, 6), "net": "alex",
            "device": "cpu", "input_size": list(size_a), "version": version("lpips") if _MODEL is model else "injected"}


def compare(before: bytes, current: bytes, *, model=None) -> dict:
    """Entry point used by pixel_comparison. Returns availability info or the distance."""
    if model is None:
        status = availability()
        if not status["available"]:
            return status
        try:
            model = _load_model()
        except Exception as error:  # A corrupt or partial cache must degrade, never crash a review.
            return {"available": False, "reason": f"LPIPS 模型加载失败：{type(error).__name__}"}
    try:
        return score(model, before, current)
    except Exception as error:
        return {"available": False, "reason": f"LPIPS 计算失败：{type(error).__name__}"}


def _setup() -> int:
    print("即将下载 LPIPS (AlexNet) 预训练权重到本地 torch hub 缓存，需要联网。")
    try:
        import lpips
    except Exception as error:
        print(f"缺少依赖：{error}。请先安装可选依赖：pip install 'ruojing-core[lpips]'", file=sys.stderr)
        return 2
    try:
        lpips.LPIPS(net="alex", verbose=False)
    except Exception as error:
        print(f"下载或加载失败：{error}", file=sys.stderr)
        return 1
    print("LPIPS 权重已缓存，之后可离线计算。")
    return 0


if __name__ == "__main__":
    if "--setup" in sys.argv[1:]:
        raise SystemExit(_setup())
    status = availability()
    print(status)
    raise SystemExit(0 if status["available"] else 1)
