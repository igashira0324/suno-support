"""主旋律を弾いている楽器の音を、音符に直す (basic-pitch、Apache-2.0、CPU で 1 分ほど)。hear.py choose からも使う。

    server/venv lead_notes.py ov_xxxxxxxx [--stem <その楽器だけの WAV>]
出力: work/<ov_…>/_lead/piano_notes.json = [[始まり秒, 終わり秒, 高さ, 強さ], …]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent


def notes_of(stem: Path) -> list:
    """[[始まり秒, 終わり秒, 高さ, 強さ], …]"""
    import contextlib
    import io
    from basic_pitch import ICASSP_2022_MODEL_PATH
    from basic_pitch.inference import Model, predict
    path = Path(ICASSP_2022_MODEL_PATH)
    onnx = path.with_suffix(".onnx") if path.with_suffix(".onnx").exists() else path
    with contextlib.redirect_stdout(io.StringIO()):
        _, _, events = predict(str(stem), Model(str(onnx)), onset_threshold=0.45, frame_threshold=0.25, minimum_note_length=60,
                               minimum_frequency=60, maximum_frequency=3000, melodia_trick=True)
    return sorted([round(float(s), 3), round(float(e), 3), int(p), round(float(v), 3)] for s, e, p, v, _ in events)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--stem", type=Path)
    a = ap.parse_args()
    began, stem = time.time(), a.stem or Path(json.loads((HERE / "work" / a.task / "_lead" / "song.json").read_text(encoding="utf-8"))["stem"])
    notes = notes_of(stem)
    out = HERE / "work" / a.task / "_lead"
    out.mkdir(parents=True, exist_ok=True)
    (out / "piano_notes.json").write_text(json.dumps(notes), encoding="utf-8")
    print(f"{len(notes)} 音 ({time.time() - began:.0f} 秒)、高さ {min(n[2] for n in notes)}〜{max(n[2] for n in notes)}")


if __name__ == "__main__":
    main()
