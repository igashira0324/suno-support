#!/usr/bin/env python3
"""SheetSage2 でインスト音源をメロディ ABC 譜に採譜する (SheetSage2 専用 venv で実行)。

公式の `models/SheetSage2/infer.py` を使わずこのラッパーを置いている理由:
infer.py は親エンコーダ MERT-v2-FullSong の場所を指定できず、ローカルに取得済みの
スナップショットがあっても Hugging Face から 2.4GB を再取得してしまう。
SheetSage2 の `from_pretrained` は `base_model_path` を受け付ける (公式スキルの
transcribe.py も --base-model で同じ経路を使う) ので、ローカル配置を渡して
`local_files_only=True` で完全オフライン実行する。呼び出し自体は
公式 docs/covers.md の Transformers 例と同じ `model.transcribe(...)`。

進捗は `[SheetSage2] Window i/n` 形式で stdout に出し、アプリ側がパースする。
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path)
    parser.add_argument("--model", type=Path, required=True, help="models/SheetSage2 スナップショット")
    parser.add_argument("--base-model", type=Path, help="models/MERT-v2-FullSong スナップショット")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--melody-only", action="store_true")
    parser.add_argument("--max-seconds", type=float)
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--dtype", choices=("bf16", "fp32"), default="bf16")
    args = parser.parse_args()

    if not args.audio.is_file():
        print(f"[SheetSage2] 入力音声が見つかりません: {args.audio}", file=sys.stderr)
        return 2
    args.output.mkdir(parents=True, exist_ok=True)

    try:
        import torch
        from transformers import AutoModel

        torch.set_num_threads(min(4, torch.get_num_threads()))
        device = args.device
        if device == "cuda" and not torch.cuda.is_available():
            print("[SheetSage2] CUDA が使えないため CPU で実行します (かなり遅くなります)", flush=True)
            device = "cpu"

        loader = {"trust_remote_code": True, "local_files_only": True}
        if args.base_model:
            # ローカルの MERT スナップショットを親として使う。重みの sha256 は
            # SheetSage2 の config に固定されており、不一致ならここで弾かれる。
            loader["base_model_path"] = str(args.base_model)
        print(f"[SheetSage2] モデルを読み込み中 ({device})...", flush=True)
        model = AutoModel.from_pretrained(str(args.model), **loader).eval().to(device)

        def progress(value):
            if value.get("stage") == "encoding":
                print(f"[SheetSage2] Window {value.get('window')}/{value.get('windows')}", flush=True)

        options = {"dtype": args.dtype, "preset": "default", "progress": progress}
        if args.max_seconds:
            options["max_seconds"] = args.max_seconds
        if args.melody_only:
            options["melody_only"] = True

        print("[SheetSage2] 採譜を開始します", flush=True)
        result = model.transcribe(str(args.audio), output_dir=str(args.output), **options)

        score = args.output / "score.abc"
        if result.get("abc_error") or not result.get("abc"):
            raise RuntimeError(f"ABC 譜を生成できませんでした: {result.get('abc_error') or 'abc が空'}")
        if not score.is_file():
            raise RuntimeError("score.abc が保存されませんでした")

        summary = {
            "status": "complete",
            "melody_only": bool(args.melody_only),
            "warnings": [str(w) for w in (result.get("warnings") or [])],
            "score": str(score),
        }
        (args.output / "transcription_manifest.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[SheetSage2] 完了: {score}", flush=True)
        return 0
    except Exception as exc:  # noqa: BLE001 - 失敗理由をアプリに残す
        (args.output / "failure.json").write_text(json.dumps(
            {"status": "failed", "type": type(exc).__name__, "error": str(exc),
             "traceback": traceback.format_exc()}, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[SheetSage2] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
