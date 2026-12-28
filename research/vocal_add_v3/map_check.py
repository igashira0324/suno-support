"""song_map の結果を見る: 区切り・和音・歌詞の置き方。

    python map_check.py <ov_xxxxxxxx か音声> [--lyrics ov_xxxxxxxx] [--structure structure.lab] [--bars]
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import pickle
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
if os.name == "nt":
    ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "server"))

import song_map as sm  # noqa: E402
from lead_placement import map_of  # noqa: E402


def overlay(task: str) -> dict:
    return json.loads((ROOT / "outputs/vocal_overlay" / task / "overlay.json").read_text(encoding="utf-8"))


def blocks_of(lyrics: str):
    from overlay_sections import _blocks, lyric_blocks
    return lyric_blocks(_blocks(lyrics))


def cached_map(path: str, cache: Path, fresh: bool = False, lead=None):
    """曲の地図。保存したもの (自分で書いた控え) は、解析のコードか、伴奏か採譜の中身を変えたら使わない。lead = 主旋律 (lead_placement.lead_in。1 拍目の決めにくい曲と、テンポの変わる曲で、その拍も使う)。"""
    code = max((ROOT / "server" / f"{name}.py").stat().st_mtime for name in ("song_map", "beats", "music_key", "lead_placement"))
    heard = hashlib.sha1(repr((list(lead), getattr(lead, "heads", ()), getattr(lead, "beats", ()))).encode()).hexdigest() if lead else ""
    audio = hashlib.sha1(Path(path).read_bytes()).hexdigest()
    if not fresh and cache.exists() and cache.stat().st_mtime > code:
        kept = pickle.loads(cache.read_bytes())
        if isinstance(kept, dict) and kept["audio"] == audio and (not lead or kept["lead"] == heard):
            return kept["song"]
    song = map_of(path, lead)
    cache.write_bytes(pickle.dumps({"audio": audio, "song": song, "lead": heard}))
    return song


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("song")
    ap.add_argument("--lyrics")
    ap.add_argument("--structure")
    ap.add_argument("--bars", action="store_true")
    ap.add_argument("--fresh", action="store_true", help="保存した解析を使わない")
    a = ap.parse_args()
    path = overlay(a.song)["instrumental_path"] if a.song.startswith("ov_") else a.song
    cache = Path(__file__).parent / "work" / f"map_{Path(a.song).parent.name + '_' if not a.song.startswith('ov_') else ''}{Path(a.song).stem}.pkl"
    song = cached_map(path, cache, a.fresh)
    if song is None:
        raise SystemExit("拍を取れませんでした")
    print(f"{song.duration:.1f}s  {song.tempo:.1f} BPM  {len(song.bars)} bars  downbeat sure {song.confidence:.2f}  "
          f"first bar {song.bars[0].start:.2f}s  keys {[(round(k.start, 1), k.name) for k in song.keys]}")
    marks = [ln.split() for ln in open(a.structure, encoding="utf-8") if ln.strip()] if a.structure else []
    placed = {}
    if a.lyrics or a.song.startswith("ov_"):
        blocks = blocks_of(overlay(a.lyrics or a.song)["result"]["lyrics_original"])
        found = sm.place(song, blocks)
        if found is None:
            print("置けませんでした")
        else:
            for p in found[0]:
                b = blocks[p.block]
                print(f"  {b.label:10s} {b.kind:7s} bars {p.bar:3d}-{p.bar + p.bars - 1:3d}  "
                      f"{song.time(p.bar):6.1f}-{song.time(p.bar + p.bars):6.1f}s  1 行 {p.bars_per_line} 小節  "
                      f"morae {b.morae}")
                placed.update({k: b.label for k in range(p.bar, p.bar + p.bars)})
            print(f"  score {found[1]:.2f}")
    if a.bars:
        for k, bar in enumerate(song.bars):
            ref = next((m[-1] for m in marks if float(m[0]) <= bar.start + 0.5 < float(m[1])), "")
            print(f"{k:3d} {bar.start:6.1f} {bar.level:6.1f} {'*' * int(round(bar.novelty * 10)):10s} "
                  f"{bar.chords[0]:4s}{bar.chords[1]:4s} {ref:10s} {placed.get(k, '')}")


if __name__ == "__main__":
    main()
