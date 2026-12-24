"""調の推定を、正解 (生成に使った楽譜の K:) の分かる保存曲で比べる。

    server/venv key_check.py        先頭 120 秒の平均 (これまで) と、music_key (曲全体・転調つき) を比べる
"""
from __future__ import annotations

import re
import sys
import time
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "server"))

import numpy as np  # noqa: E402

NOTE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def scale_of(name: str) -> int:
    """調名を、同じ音階の長調の主音 (0–11) にする。Em も E minor も G major も 7。"""
    m = re.match(r"([A-G])([#b♯♭]?)\s*(m(?!aj)|min)?", name.strip())
    root = NOTE[m.group(1)] + {"#": 1, "♯": 1, "b": -1, "♭": -1}.get(m.group(2), 0)
    return (root + (3 if m.group(3) else 0)) % 12


def songs() -> list:
    """(音声, 楽譜) の一覧。ACE Music の楽譜は melody_stats.py が work/own_*.abc に取り出したもの。"""
    found = [(p.parent / "audio.flac", p) for p in sorted((ROOT / "outputs/yue2").glob("yue2gen_*/out/song/score.abc"))]
    for p in sorted((HERE / "work").glob("own_*.abc")):
        found += [(d / "music.wav", p) for d in (ROOT / "outputs/acemusic").glob(p.stem[4:] + "*")]
    return [(audio, score.read_text(encoding="utf-8")) for audio, score in found if audio.exists()]


def averaged(y, sr) -> str:
    """これまでの方法: 先頭 120 秒のクロマを平均し、24 の調の型と比べる。"""
    import librosa
    chroma = librosa.feature.chroma_cqt(y=y[:120 * sr], sr=sr).mean(axis=1)
    major = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
    minor = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
    names = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
    return max((float(np.corrcoef(np.roll(chroma, -i), p)[0, 1]), names[i] + kind)
               for i in range(12) for p, kind in ((major, " major"), (minor, " minor")))[1]


def main() -> None:
    import librosa
    from beats import tempo_of
    from music_key import region_between, regions_of_file
    right = {"averaged": 0, "music_key": 0, "tempo": 0}
    for audio, score in songs():
        keys, tempos = re.findall(r"K:\s*([A-G][#b]?m?)", score), re.findall(r"Q:\s*1/4\s*=\s*([\d.]+)", score)
        started = time.time()
        y, sr = librosa.load(audio, sr=22050, mono=True)
        old = averaged(y, sr)
        t1 = time.time()
        regions = regions_of_file(audio)
        new = region_between(regions, 0.0, regions[-1].end).name
        t2 = time.time()
        tempo = tempo_of(y, sr)
        ok = {"averaged": scale_of(old) == scale_of(keys[0]), "music_key": scale_of(new) == scale_of(keys[0]),
              "tempo": bool(tempos) and tempo is not None and min(abs(tempo * f / float(tempos[0]) - 1) for f in (0.5, 1, 2)) < 0.01}
        for k, v in ok.items():
            right[k] += v
        print(f"{audio.parts[-2][:8]:8s} {len(y) / sr:5.0f}s  正解 {keys[0]:3s} {tempos[:1]}  平均 {old:9s} {'○' if ok['averaged'] else '×'} ({t1 - started:.0f}s)"
              f"  music_key {new:9s} {'○' if ok['music_key'] else '×'} ({t2 - t1:.0f}s) {[f'{r.start:.0f}s {r.name}' for r in regions][:4]}"
              f"  テンポ {tempo and round(tempo, 1)} {'○' if ok['tempo'] else '×'}", flush=True)
    print(right)


if __name__ == "__main__":
    main()
