"""作り直した曲 (歌と伴奏が一緒のもの) の、最後の音の仕上げと書き出し。CPU、1 本 10 秒。

    server/venv master.py 入力.wav 出力.mp3 [--as-is]        --as-is = 仕上げ済みの曲 (band_join.py・produce.py の render.wav) を、MP3 にするだけ
"""
import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE.parents[1] / "vocal_add_v3"), str(HERE.parents[2] / "server")]

if __name__ == "__main__":
    import soundfile as sf
    from mix_profile import loudness
    from mixdown import finish, load
    from produce import AIM, SR, glue, tilt
    ap = argparse.ArgumentParser()
    ap.add_argument("source", type=Path)
    ap.add_argument("target", type=Path)
    ap.add_argument("--as-is", action="store_true")
    a = ap.parse_args()
    a.target.parent.mkdir(parents=True, exist_ok=True)
    note = {}
    with tempfile.TemporaryDirectory() as tmp:
        wav = a.source
        if not a.as_is:
            x = load(a.source)
            x, note["glue_db"] = glue(x, 1.5)
            x, note["tilt_db"] = tilt(x, AIM, 0.6, 4.0)
            x, _, _ = finish(x, [], -13.5)
            wav = Path(tmp) / "m.wav"
            sf.write(wav, x.T, SR, subtype="PCM_24")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(wav), "-c:a", "libmp3lame", "-b:a", "256k", str(a.target)], check=True)
    print(a.target.name, json.dumps({**note, **loudness(a.target)}, ensure_ascii=False), f"{a.target.stat().st_size / 1e6:.1f} MB")
