"""Model files: where they live and how to fetch them.

Models are stored in ~/.pronunciation-coach/models (about 1.7 GB), outside the
installed package, so reinstalling or upgrading doesn't download them again.

Downloading uses the system curl: it resumes interrupted downloads (-C -),
follows the user's proxy settings (including SOCKS, which broke Python's HTTP
client on some networks), and needs nothing installed. If huggingface.co is not
reachable, the hf-mirror.com mirror is tried (commonly used from China).
"""
import os
import shutil
import subprocess
import sys
import time

from .db import DB_PATH

MODELS_DIR = os.environ.get("COACH_MODELS_DIR") or os.path.join(os.path.dirname(DB_PATH), "models")
_LEGACY_DIR = os.path.join(os.path.dirname(__file__), "..", "models")   # dev checkouts

ENDPOINTS = [e for e in [os.environ.get("COACH_HF_ENDPOINT"),
                         "https://huggingface.co", "https://hf-mirror.com"] if e]

# name -> (repo, {file: size in bytes})
MODELS = {
    "whisper-small.en-mlx": ("mlx-community/whisper-small.en-mlx", {
        "config.json": 266,
        "weights.npz": 481306200,
    }),
    "wav2vec2-lv-60-espeak-cv-ft": ("facebook/wav2vec2-lv-60-espeak-cv-ft", {
        "config.json": 1856,
        "preprocessor_config.json": 212,
        "special_tokens_map.json": 85,
        "tokenizer_config.json": 321,
        "vocab.json": 4637,
        "pytorch_model.bin": 1263535127,
    }),
}


def path(name: str) -> str:
    """Directory of a model, preferring the user models dir, then a dev checkout."""
    for base in (MODELS_DIR, _LEGACY_DIR):
        d = os.path.join(base, name)
        if _complete(d, MODELS[name][1]):
            return os.path.abspath(d)
    return os.path.join(MODELS_DIR, name)


def _complete(d: str, files: dict[str, int]) -> bool:
    return all(os.path.exists(os.path.join(d, f)) and os.path.getsize(os.path.join(d, f)) == size
               for f, size in files.items())


def missing() -> list[str]:
    return [n for n, (_, files) in MODELS.items() if not _complete(path(n), files)]


def total_bytes(names) -> int:
    return sum(sum(MODELS[n][1].values()) for n in names)


def _reachable(endpoint: str) -> bool:
    r = subprocess.run(["curl", "-sSfI", "-m", "12", "-o", "/dev/null", f"{endpoint}/api/models/gpt2"],
                       capture_output=True)
    return r.returncode == 0


def _pick_endpoint() -> str:
    for e in ENDPOINTS:
        if _reachable(e):
            return e
    raise RuntimeError("连不上 huggingface.co，也连不上镜像 hf-mirror.com。请检查网络或代理设置后重试。")


def _fetch(url: str, dest: str, size: int, tries: int = 30):
    part = dest + ".part"
    for i in range(tries):
        have = os.path.getsize(part) if os.path.exists(part) else 0
        if have == size:
            break
        if have > size:          # corrupt partial file: start over
            os.unlink(part)
        cmd = ["curl", "-fL", "-C", "-", "--retry", "3", "--speed-limit", "10000", "--speed-time", "60",
               "-o", part, url]
        cmd.insert(1, "-#" if size > 1_000_000 and sys.stderr.isatty() else "-sS")
        r = subprocess.run(cmd)
        if r.returncode == 0 and os.path.getsize(part) == size:
            break
        time.sleep(min(2 + i, 10))
    if not os.path.exists(part) or os.path.getsize(part) != size:
        raise RuntimeError(f"下载失败：{url}（可以重新运行 coach download，会从断点继续）")
    os.replace(part, dest)


def download(names=None, echo=print):
    names = names or missing()
    if not names:
        echo("模型都已经下载好了。")
        return
    need = total_bytes(names)
    os.makedirs(MODELS_DIR, exist_ok=True)
    free = shutil.disk_usage(MODELS_DIR).free
    if free < need * 1.1:
        raise RuntimeError(f"磁盘空间不够：需要约 {need / 1e9:.1f} GB，剩余 {free / 1e9:.1f} GB")
    endpoint = _pick_endpoint()
    echo(f"下载模型（约 {need / 1e9:.1f} GB，只需一次；中断后重新运行会从断点继续）")
    echo(f"来源：{endpoint}")
    for n in names:
        repo, files = MODELS[n]
        d = os.path.join(MODELS_DIR, n)
        os.makedirs(d, exist_ok=True)
        for f, size in files.items():
            dest = os.path.join(d, f)
            if os.path.exists(dest) and os.path.getsize(dest) == size:
                continue
            if size > 1_000_000:
                echo(f"  {n}/{f}（{size / 1e6:.0f} MB）")
            _fetch(f"{endpoint}/{repo}/resolve/main/{f}", dest, size)
    echo("✓ 模型下载完成")


def ensure(echo=print):
    """Download missing models, or fail with a clear message if we can't."""
    if missing():
        download(echo=echo)
