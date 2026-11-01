#!/usr/bin/env python3
"""YuE2 Studio セットアップ: 公式 YuE2 (yue2-infer 0.1.6) と SheetSage2 を導入する。

YuE2 / SheetSage2 / 本アプリの server は torch・transformers・numpy のピンが全て衝突するため、
公式ドキュメントの指示どおり **それぞれ独立した venv** に入れ、ファイル(音声/ABC)だけを受け渡す。

    <repo>/yue2/
      YuE/                    公式リポジトリ (pip install 元 + examples)
      .venv-yue2/             Python 3.12 / torch 2.10.0+cu128 / yue2-infer 0.1.6
      .venv-sheetsage2/       Python 3.10 / torch 2.8.0+cu126 / transformers 4.45.2
      models/YuE2-3B/         YuE2 CLI が YUE2_KIT 経由でローカル検出する配置
      models/YuE2-Vae/
      models/SheetSage2/      infer.py 同梱スナップショット
      models/MERT-v2-FullSong/  SheetSage2 が自動ロードする親エンコーダ

各ステージは冪等。中断しても再実行すれば済んだ所は飛ばす。

使い方:
    py -3.12 scripts/setup_yue2.py                 # 全ステージ
    py -3.12 scripts/setup_yue2.py --stage yue2    # YuE2 本体のみ
    py -3.12 scripts/setup_yue2.py --stage doctor  # 環境診断のみ
    py -3.12 scripts/setup_yue2.py --skip-sheetsage2
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

if sys.platform == "win32":
    # cp932 では公式ログの記号や日本語が落ちるため UTF-8 に固定する。
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

REPO_ROOT = Path(__file__).resolve().parent.parent
KIT = REPO_ROOT / "yue2"
YUE_SRC = KIT / "YuE"
VENV_YUE2 = KIT / ".venv-yue2"
VENV_SS2 = KIT / ".venv-sheetsage2"
MODELS = KIT / "models"

YUE_REPO_URL = "https://github.com/multimodal-art-projection/YuE.git"
YUE_TAG = "yue2-v0.1.6"

# 公式 README / models-and-setup.md のピン。勝手に緩めない。
TORCH_YUE2 = ("torch==2.10.0", "https://download.pytorch.org/whl/cu128")
TORCH_SS2 = (("torch==2.8.0", "torchaudio==2.8.0"), "https://download.pytorch.org/whl/cu126")

WEIGHTS_YUE2 = [("m-a-p/YuE2-3B", "YuE2-3B"), ("m-a-p/YuE2-Vae", "YuE2-Vae")]
WEIGHTS_SS2 = [("m-a-p/SheetSage2", "SheetSage2"), ("m-a-p/MERT-v2-FullSong", "MERT-v2-FullSong")]


def log(msg: str) -> None:
    print(f"[setup_yue2] {msg}", flush=True)


def run(cmd: list[str], *, cwd: Path | None = None, env: dict | None = None) -> None:
    log("$ " + " ".join(str(c) for c in cmd))
    started = time.time()
    result = subprocess.run([str(c) for c in cmd], cwd=str(cwd) if cwd else None,
                            env={**os.environ, **(env or {})})
    if result.returncode != 0:
        raise SystemExit(f"失敗 (exit {result.returncode}): {' '.join(str(c) for c in cmd)}")
    log(f"  完了 {time.time() - started:.1f}s")


def venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def ensure_venv(venv: Path, launcher_arg: str) -> Path:
    python = venv_python(venv)
    if python.exists():
        log(f"venv あり: {venv.name}")
        return python
    venv.parent.mkdir(parents=True, exist_ok=True)
    base = ["py", launcher_arg] if os.name == "nt" else [f"python{launcher_arg.lstrip('-V:')}"]
    run(base + ["-m", "venv", str(venv)])
    run([python, "-m", "pip", "install", "--upgrade", "pip", "wheel"])
    return python


def dist_present(python: Path, distribution: str) -> bool:
    """配布名で導入判定する。`import yue2` はリポジトリ直下の yue2/ ディレクトリを
    名前空間パッケージとして拾ってしまい誤検出するため、モジュール名では判定しない。"""
    probe = f"import importlib.metadata as m; m.version({distribution!r})"
    return subprocess.run([str(python), "-I", "-c", probe],
                          cwd=str(python.parent), capture_output=True).returncode == 0


def pinned_ok(python: Path, requirement: str) -> bool:
    """torch==2.10.0 のようなピンが (ローカル版 +cu128 を含めて) 満たされているか。"""
    name, _, wanted = requirement.partition("==")
    probe = (
        "import importlib.metadata as m;"
        f"v=m.version({name!r});"
        "print(v.split('+')[0])"
    )
    result = subprocess.run([str(python), "-I", "-c", probe], cwd=str(python.parent),
                            capture_output=True, text=True)
    return result.returncode == 0 and result.stdout.strip() == wanted


def clone_yue() -> None:
    if (YUE_SRC / "pyproject.toml").exists():
        log(f"公式リポジトリあり: {YUE_SRC}")
        return
    KIT.mkdir(parents=True, exist_ok=True)
    if YUE_SRC.exists():
        shutil.rmtree(YUE_SRC)
    try:
        run(["git", "clone", "--depth", "1", "--branch", YUE_TAG, YUE_REPO_URL, str(YUE_SRC)])
    except SystemExit:
        log(f"タグ {YUE_TAG} が取得できないため main を使う")
        run(["git", "clone", "--depth", "1", YUE_REPO_URL, str(YUE_SRC)])


def download_weights(python: Path, specs: list[tuple[str, str]]) -> None:
    """huggingface_hub.snapshot_download でローカル配置。完了済みは HF 側が差分判定する。"""
    MODELS.mkdir(parents=True, exist_ok=True)
    for repo_id, local_name in specs:
        target = MODELS / local_name
        script = (
            "import sys\n"
            "from huggingface_hub import snapshot_download\n"
            "p = snapshot_download(repo_id=sys.argv[1], local_dir=sys.argv[2],\n"
            "                      max_workers=4, tqdm_class=None)\n"
            "print('downloaded ->', p)\n"
        )
        log(f"重みを取得: {repo_id} -> {target}")
        run([python, "-c", script, repo_id, str(target)])


def stage_yue2() -> None:
    log("=== ステージ 1/3: YuE2 本体 (Python 3.12) ===")
    clone_yue()
    python = ensure_venv(VENV_YUE2, "-3.12")
    if pinned_ok(python, TORCH_YUE2[0]):
        log("torch 2.10.0 あり")
    else:
        run([python, "-m", "pip", "install", TORCH_YUE2[0], "--index-url", TORCH_YUE2[1]])
    if dist_present(python, "yue2-infer"):
        log("yue2-infer あり")
    else:
        # 公式リポジトリからのインストール。PyPI の同名パッケージは公式が明確に禁じている。
        run([python, "-m", "pip", "install", str(YUE_SRC)])
    download_weights(python, WEIGHTS_YUE2)


def stage_sheetsage2() -> None:
    log("=== ステージ 2/3: SheetSage2 (Python 3.10) ===")
    python = ensure_venv(VENV_SS2, "-3.10")
    if not dist_present(python, "huggingface-hub"):
        run([python, "-m", "pip", "install", "huggingface-hub==0.36.0"])
    download_weights(python, WEIGHTS_SS2)
    if pinned_ok(python, "torch==2.8.0") and pinned_ok(python, "torchaudio==2.8.0"):
        log("torch/torchaudio 2.8.0 あり")
    else:
        run([python, "-m", "pip", "install", *TORCH_SS2[0], "--index-url", TORCH_SS2[1]])
    reqs = MODELS / "SheetSage2" / "requirements.txt"
    if not reqs.exists():
        raise SystemExit(f"requirements.txt が見つからない: {reqs}")
    if dist_present(python, "mir_eval") and pinned_ok(python, "transformers==4.45.2"):
        log("SheetSage2 依存あり")
    else:
        run([python, "-m", "pip", "install", "-r", str(reqs)])


def stage_doctor() -> None:
    log("=== ステージ 3/3: 環境診断 (yue2 doctor) ===")
    python = venv_python(VENV_YUE2)
    if not python.exists():
        raise SystemExit("YuE2 venv が無い。--stage yue2 を先に実行する。")
    report_path = KIT / "doctor.json"
    # cwd を KIT にする: リポジトリ直下だと yue2/ が名前空間パッケージとして
    # インストール済み yue2 パッケージを隠してしまう。
    run([python, "-m", "yue2.cli", "doctor", "--budget", "12", "--output", str(report_path)],
        cwd=KIT, env={"YUE2_KIT": str(KIT)})
    report = json.loads(report_path.read_text(encoding="utf-8"))
    log(f"依存関係: {'OK' if report.get('dependencies_ready') else 'NG'}")
    for device in report.get("cuda", []):
        gib = device["memory_gib"]
        cc = device["compute_capability"]
        log(f"GPU{device['id']}: {device['name']} {gib:.1f} GiB / compute {cc[0]}.{cc[1]}")
        if gib < 23.0:
            log(f"  ⚠ 公式要件は 24GB。{gib:.1f}GB では --budget {round(gib)} --offload-ar でも "
                "OOM の可能性がある(実測が必要)。")
        if tuple(cc) < (8, 9):
            log("  ⚠ compute 8.9 未満のため --quantization fp8 は使用不可 (bf16 のみ)。")
    log(f"モデル: {report.get('model')}")
    log(f"VAE   : {report.get('vae')}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--stage", choices=("all", "yue2", "sheetsage2", "doctor"), default="all")
    parser.add_argument("--skip-sheetsage2", action="store_true",
                        help="インスト採譜 (音源→メロディABC) を入れない")
    args = parser.parse_args()

    log(f"kit: {KIT}")
    started = time.time()
    if args.stage in ("all", "yue2"):
        stage_yue2()
    if args.stage in ("all", "sheetsage2") and not args.skip_sheetsage2:
        stage_sheetsage2()
    if args.stage in ("all", "doctor"):
        stage_doctor()
    log(f"セットアップ完了 ({time.time() - started:.0f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
