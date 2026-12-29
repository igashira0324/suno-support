"""ミキサーの計算: 利用者が動かした内容と、画面に渡すトラックごとの音。アプリの「ミキサー」(src/features/song-vocal/mixer) と、仕上げの mix_engineer.py が使う。

DAW (REAPER など、音をトラックに分けて並べ、聴きながら混ぜるソフト) の考え方のうち、AI ミックスに足りなかったものを、自分たちで作った:
その場で聴きながら動かす・1 行ずつ音量を変える・消す・これだけ聴く・元に戻す・歌い直しの候補から選ぶ (mix_takes.py)。

  動かした内容 (moves)   {"tracks": {トラック: {"gain": dB, "off": 消す}}, "blocks": {トラック: {行: dB}}, "takes": {行: 歌い直しの名前}}
                         どれも、自動で決めた仕上げからの差。空なら、自動のまま。音そのものは書き換えないので、いつでも元に戻せる
  画面に渡すもの         work/<曲>/<版>_ai/desk/ に、desk.json (行・波形)、トラックごとの FLAC (足すと、自動のままの AI ミックスになる)、power (大きさの計算用)

聴いたとおりに仕上がるように、画面と仕上げは、同じ式で倍率を決める (decibels・gain_line・loudness)。画面の側は mixer/moves.ts。片方だけを変えない。
"""
from __future__ import annotations

import base64
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Tuple

import numpy as np

SR = 48000
VOICES = {"lead": "歌", "space": "歌の響き", "double": "重ねる声", "alto": "アルト", "soprano": "ソプラノ"}
BAND = {"guide": "歌と同じ旋律を弾く音", "guitar": "ギター", "piano": "ピアノ", "other": "シンセや弦など", "vocals": "笛やバイオリンなど", "bass": "ベース", "drums": "ドラム", "rest": "そのほかの伴奏"}
TRACKS = {**VOICES, **BAND}
FOLLOW = {"space": "lead"}                        # 響きは、もとの歌といっしょに大きくも小さくもなり、歌を消せば消える
LEAST, MOST = -12.0, 6.0                          # 動かせる幅 (dB)。それより小さくしたいときは、消す
REST = 2.0                                        # 歌がこれより長く (秒) 休む所は、1 つのブロックにする
CHUNK = 2.0                                       # 画面に渡す音の 1 コマ (秒)
ROOM = 2.0                                        # 音は、この倍率で割って置く (1 本ずつだと、足した曲より山が高いことがある)
PEAKS = 20                                        # 波形の細かさ (1 秒に)
LOUD = -14.0                                      # 仕上げの大きさ (LUFS)


class Bad(ValueError):
    """動かした内容が正しくない。"""


# ── 時間の区切り ─────────────────────────────────────────────────────────

class Block(NamedTuple):
    id: str                                       # "203" = 区間 2 の 4 行め、"203+" = そのあとの、歌の休む所、"0" = 歌い出しの前
    start: float
    end: float
    text: str
    label: str
    kind: str                                     # verse・chorus など。歌の休む所は rest


Edge = Tuple[float, float]


def blocks_of(lines: Sequence, seconds: float) -> Tuple[List[Block], List[Edge]]:
    """(曲を、歌詞の行ごとに区切ったブロック, となりのブロックへ移る時間 (始まり, 終わり))。lines には、id・start・end・text・label・kind がある。
    ブロックは、曲の始めから終わりまで、すき間なく並ぶ。音量は、歌の休みの中で移す (子音は、音の頭より 0.1 秒ほど早く鳴り始めるので、その前に移し終える)。"""
    spots: List[Block] = []
    lines = sorted(lines, key=lambda x: x.start)
    if not lines or lines[0].start >= REST:
        spots.append(Block("0", 0.0, lines[0].start if lines else seconds, "", "前奏" if lines else "", "rest"))
    for k, a in enumerate(lines):
        last = k + 1 == len(lines)
        after = seconds if last else lines[k + 1].start
        spots.append(Block(str(a.id), a.start, a.end, a.text, a.label, a.kind))
        if after - a.end >= REST:
            spots.append(Block(f"{a.id}+", a.end, after, "", "後奏" if last else "間奏", "rest"))
    edges: List[Edge] = []
    for p, q in zip(spots, spots[1:]):
        a, b = p.end + 0.05, q.start - 0.15
        if q.kind == "rest":                                                              # 歌い終わりの余韻が、消えてから
            a, b = p.end + 0.15, p.end + 0.65
        elif p.kind == "rest":
            a = b - 0.4
        if b - a < 0.06:                                                                  # 息継ぎのない所では、境目の 0.06 秒で
            middle = (p.end + q.start) / 2 - 0.03
            a, b = middle - 0.03, middle + 0.03
        a = max(a, b - 0.5, edges[-1][1] + 0.01 if edges else 0.0)
        edges.append((round(a, 3), round(max(b, a + 0.02), 3)))
    cuts = [0.0, *((a + b) / 2 for a, b in edges), seconds]
    return [s._replace(start=round(a, 3), end=round(b, 3)) for s, a, b in zip(spots, cuts, cuts[1:])], edges


# ── 動かした内容 ─────────────────────────────────────────────────────────

def nothing() -> dict:
    return {"tracks": {}, "blocks": {}, "takes": {}}


def _db(value: Any) -> float:
    try:
        got = round(float(value), 1)
    except (TypeError, ValueError):
        raise Bad("音量は、数字 (dB) で書いてください") from None
    if not LEAST <= got <= MOST:                                                          # 数でないもの (nan) も、ここで断る
        raise Bad(f"音量は、{LEAST:.0f}〜+{MOST:.0f} dB で動かしてください".replace("-", "−"))
    return got


def clean(moves: Any) -> dict:
    """形を確かめて、動かしていないもの (0 dB) を除く。同じ動かし方なら、同じ形になる。"""
    if not isinstance(moves, dict) or not all(isinstance(moves.get(k, {}), dict) for k in ("tracks", "blocks", "takes")):
        raise Bad("ミキサーの内容を読めません")
    out = nothing()
    for key, own in moves.get("tracks", {}).items():
        if key not in TRACKS or not isinstance(own, dict):
            raise Bad(f"「{key}」というトラックはありません")
        kept = {**({"gain": g} if (g := _db(own.get("gain", 0))) else {}), **({"off": True} if own.get("off") else {})}
        if kept:
            out["tracks"][key] = kept
    for key, own in moves.get("blocks", {}).items():
        if key not in TRACKS or not isinstance(own, dict):
            raise Bad(f"「{key}」というトラックはありません")
        kept = {str(k): g for k, v in own.items() if (g := _db(v))}
        if kept:
            out["blocks"][key] = kept
    out["takes"] = {str(k): str(v) for k, v in moves.get("takes", {}).items() if v}
    return out


def decibels(moves: dict, key: str, block: str) -> Optional[float]:
    """その所の上げ下げ (dB)。消してあれば None。"""
    total = 0.0
    for k in filter(None, (key, FOLLOW.get(key))):
        own = moves["tracks"].get(k, {})
        if own.get("off"):
            return None
        total += own.get("gain", 0.0) + moves["blocks"].get(k, {}).get(block, 0.0)
    return total


def gain_line(moves: dict, key: str, blocks: Sequence[Block], edges: Sequence[Edge]) -> Tuple[np.ndarray, np.ndarray]:
    """トラックの倍率の折れ線 (時刻, 倍率)。ブロックの中は同じ値で、境目はまっすぐ移す。"""
    gains = [0.0 if (d := decibels(moves, key, b.id)) is None else 10 ** (d / 20) for b in blocks]
    t, y = [0.0], [gains[0]]
    for (a, b), g, h in zip(edges, gains, gains[1:]):
        t, y = [*t, a, b], [*y, g, h]
    return np.array(t), np.array(y)


def apply(tracks: Dict[str, np.ndarray], moves: dict, blocks: Sequence[Block], edges: Sequence[Edge], sr: int = SR) -> Dict[str, np.ndarray]:
    """動かしたとおりにしたトラック。動かしていないトラックは、そのまま返す。"""
    out, at = {}, None
    for key, x in tracks.items():
        t, y = gain_line(moves, key, blocks, edges)
        if (y != 1).any():
            at = np.arange(x.shape[1]) / sr if at is None else at
            x = x * np.interp(at, t, y).astype(np.float32)
        out[key] = x
    return out


def told(moves: dict, blocks: Sequence[Block], takes: Optional[Dict[str, List[dict]]] = None) -> List[str]:
    """動かした内容を、言葉で。takes = 歌い直しの候補 (mix_takes.choices)"""
    from follow_lead import clock
    number = {(b, x["name"]): x["number"] for b, rows in (takes or {}).items() for x in rows}
    say = lambda db: f"{db:+g} dB".replace("-", "−")  # noqa: E731
    where = {b.id: f"{clock(b.start)} " + (f"「{b.text}」" if b.text else b.label) for b in blocks}
    out = [f"{TRACKS[k]}を消した" if own.get("off") else f"{TRACKS[k]} {say(own['gain'])}" for k, own in moves["tracks"].items()]
    out += [f"{where[b]} の{TRACKS[k]} {say(db)}" for k, own in moves["blocks"].items() for b, db in own.items() if b in where]
    return out + [f"{where[b]} の歌を、{number.get((b, name), '別')}{' 番' if (b, name) in number else ''}の候補に" for b, name in moves["takes"].items() if b in where]


# ── 大きさの計算 ─────────────────────────────────────────────────────────

def power_of(tracks: Sequence[np.ndarray], sr: int = SR) -> np.ndarray:
    """0.1 秒ごとの、トラックどうしの掛け合わせ (聞こえの重みは、放送の規格 ITU-R BS.1770 と同じ) → (コマ, 組)。組は np.triu_indices の順で、ちがうトラックの組は 2 倍してある。
    トラックの倍率を g とすると、そのコマの大きさは Σ g_i g_j P_ij。これがあれば、音を鳴らさずに、動かしたあとの曲全体の大きさが分かる。"""
    from pyloudnorm import Meter
    from scipy.signal import lfilter
    step = sr // 10
    n = tracks[0].shape[1] // step

    def heard(x: np.ndarray) -> np.ndarray:
        y = x[:, :n * step].astype(np.float64)
        for f in Meter(sr)._filters.values():
            y = f.passband_gain * lfilter(f.b, f.a, y)
        return y.reshape(2, n, step).transpose(1, 0, 2).reshape(n, -1).astype(np.float32)
    with ThreadPoolExecutor(3) as pool:
        x = np.stack(list(pool.map(heard, tracks)), 1)                                    # (コマ, トラック, 左右 × サンプル)
    whole = np.matmul(x, x.transpose(0, 2, 1)) / step
    i, j = np.triu_indices(len(tracks))
    return (whole[:, i, j] * np.where(i == j, 1, 2)).astype(np.float32)


def loudness(power: np.ndarray, gains: np.ndarray) -> float:
    """曲全体の大きさ (LUFS)。gains = (コマ, トラック) の倍率。"""
    i, j = np.triu_indices(gains.shape[1])
    each = (gains[:, i] * gains[:, j] * power).sum(1)
    four = np.convolve(each, np.ones(4) / 4, "valid")                                     # 0.4 秒の窓を、0.1 秒ずつずらす
    level = lambda x: -0.691 + 10 * np.log10(np.maximum(x, 1e-12))  # noqa: E731
    on = four[level(four) >= -70]
    if not len(on):
        return -70.0
    return float(level(on[level(on) > level(on.mean()) - 10].mean()))


def makeup(power: np.ndarray, moves: dict, keys: Sequence[str], blocks: Sequence[Block], edges: Sequence[Edge]) -> float:
    """動かしたあとで、曲全体を仕上げの大きさに戻す倍率。"""
    at = (np.arange(len(power)) + 0.5) / 10
    gains = np.stack([np.interp(at, *gain_line(moves, k, blocks, edges)) for k in keys], 1)
    got = loudness(power, gains)
    return 10 ** ((LOUD - got) / 20) if got > -60 else 1.0


# ── 画面に渡すもの ───────────────────────────────────────────────────────

def write(folder: Path, tracks: Dict[str, np.ndarray], lines: Sequence, made: dict, takes: dict, baked: Dict[str, str], sr: int = SR) -> dict:
    """トラックごとの音を置く。tracks = 仕上げの倍率を掛けたもの (足すと、自動のままの AI ミックス)。made = 何から作ったか、takes = 歌い直しの候補、baked = 歌にもう入っている、差しかえた行。
    画面が読んでいるあいだに置き替わっても困らないように、音のファイルは毎回ちがう名前にして、desk.json を最後に置き替える。"""
    import soundfile as sf
    n = next(iter(tracks.values())).shape[1]
    blocks, edges = blocks_of(lines, n / sr)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = str(time.time_ns() // 1_000_000)
    names = {k: f"{k}.{stamp}.flac" for k in tracks}

    def one(key: str) -> dict:
        x = tracks[key]
        sf.write(folder / names[key], np.clip(x.T / ROOM, -1, 1 - 2 ** -15), sr, format="FLAC", subtype="PCM_16")
        step = sr // PEAKS
        tall = np.abs(np.pad(x, ((0, 0), (0, -n % step)))).max(0).reshape(-1, step).max(1)
        return {"key": key, "name": TRACKS[key], "group": "voice" if key in VOICES else "band", "follow": FOLLOW.get(key), "file": names[key],
                "peaks": base64.b64encode(np.round(255 * np.sqrt(np.minimum(1, tall))).astype(np.uint8).tobytes()).decode()}
    with ThreadPoolExecutor(3) as pool:
        rows = list(pool.map(one, tracks))
    power_of(list(tracks.values()), sr).tofile(folder / f"power.{stamp}.f32")
    desk = {"stamp": stamp, "seconds": round(n / sr, 3), "frames": n, "rate": sr, "chunk": CHUNK, "scale": ROOM, "peak_rate": PEAKS, "lufs": LOUD, "least": LEAST, "most": MOST, "made": made,
            "tracks": rows, "blocks": [b._asdict() for b in blocks], "edges": edges, "takes": takes, "baked": baked}
    fresh = folder / "desk.new.json"
    fresh.write_text(json.dumps(desk, ensure_ascii=False), encoding="utf-8")
    fresh.replace(folder / "desk.json")
    for old in folder.iterdir():
        if old.name != "desk.json" and f".{stamp}." not in old.name:
            try:
                old.unlink()
            except OSError:                                                               # 画面が読んでいる最中。次に置き替えるときに消える
                pass
    return desk


def read(folder: Path) -> Optional[dict]:
    """置いてあるもの。まだなら None。"""
    try:
        desk = json.loads((folder / "desk.json").read_text(encoding="utf-8"))
        return desk if all((folder / t["file"]).exists() for t in desk["tracks"]) else None
    except (OSError, ValueError, KeyError):
        return None


def blocks_in(desk: dict) -> Tuple[List[Block], List[Edge]]:
    return [Block(**b) for b in desk["blocks"]], [tuple(e) for e in desk["edges"]]


def fitting(moves: dict, keys: Sequence[str], blocks: Sequence[Block], takes: dict) -> dict:
    """いまの曲にある、トラック・行・候補の分だけを残す (歌詞や楽譜を直したあとで、前に動かした内容を使うとき)。"""
    ids = {b.id for b in blocks}
    return clean({"tracks": {k: v for k, v in moves["tracks"].items() if k in keys},
                  "blocks": {k: {b: v for b, v in own.items() if b in ids} for k, own in moves["blocks"].items() if k in keys},
                  "takes": {b: name for b, name in moves["takes"].items() if name in {x["name"] for x in takes.get(b, ())}}})


def frames(desk: dict, start: float, end: float) -> Tuple[int, int]:
    """秒 → サンプル (画面の側と、同じ丸め方)"""
    return tuple(min(desk["frames"], max(0, math.floor(t * desk["rate"] + 0.5))) for t in (start, end))


def packed(sounds: Sequence[np.ndarray]) -> bytes:
    """画面に渡す形: 16 bit の整数で、トラックの左・右、次のトラックの左・右…の順。sounds は、ファイルの大きさのまま (ROOM で割ってある)"""
    return b"".join(np.ascontiguousarray(x if x.dtype == np.int16 else np.round(np.clip(x, -1, 1 - 2 ** -15) * 32768).astype(np.int16)).astype("<i2").tobytes() for x in sounds)


def sound(folder: Path, desk: dict, k: int) -> bytes:
    """k 番目のコマの、全部のトラックの音。"""
    import soundfile as sf
    a, b = frames(desk, k * desk["chunk"], (k + 1) * desk["chunk"])

    def one(row: dict) -> np.ndarray:
        with sf.SoundFile(str(folder / row["file"])) as f:
            f.seek(a)
            return f.read(b - a, dtype="int16", always_2d=True).T
    with ThreadPoolExecutor(4) as pool:
        return packed(list(pool.map(one, desk["tracks"])))


def power(folder: Path, desk: dict) -> bytes:
    return (folder / f"power.{desk['stamp']}.f32").read_bytes()
