"""楽譜 (score.json) から、人らしい歌い回しの設計図を作る。DiffSinger の途中 (音程・声の張り・音量) に加える。

  ビブラート  0.42 秒以上の音。0.12〜0.3 秒まっすぐ歌ってから、少しずつ深くする。速さ 5.4〜6.2 Hz、深さは区間の力の入れ方で変える
  しゃくり    フレーズの頭と、3 半音以上とび上がる音。1〜2 半音下から 0.09〜0.15 秒で上がる
  こぶし      サビなどの、長い音のあと下へ進む所と、力の入った長い音の頭。音階の隣の音へ一瞬だけ動いて戻る
  移り方      2 半音以上動くときは、行き先を少し越えてから落ち着く。上がる前には、わずかに沈む (人の声の癖)
  フォール    力の入ったフレーズの終わり。2〜4 半音下がりながら消える
  抑揚        フレーズの山 (高くて長い音) へ向けて大きくし、終わりで引く。区間ごとの大きさ、語の頭と拍の頭の強さ
  ささやき    静かな区間の指定した行。声の張りを抜き、音量を下げる (息の音は whisper.py で足す)

どこで何をするかは、区間の種類と音符から決める。乱数の種が同じなら、毎回同じになる。use で、使う飾りだけに絞れる。
音符に sung (実際に声が終わる時刻。ornament.py の as_sung) があれば、飾りはその手前に収める。
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence

import numpy as np

MAJOR = (0, 2, 4, 5, 7, 9, 11)
VOICELESS = {"k", "ky", "s", "sh", "t", "ty", "ch", "ts", "h", "hy", "f", "p", "py"}
KINDS = ("vibrato", "scoop", "turn", "fall", "over", "dip")           # 音程の飾りの種類 (turn = こぶし、over・dip = 移り方)
RAMP = 0.20                                      # ビブラートが深くなるまでの時間 (秒)
REST = 0.10                                      # これより長く空いたら、フレーズを分ける (秒)
# 区間の種類ごとの (力の入れ方, 息の多さ) を、区間の始まり → 終わり で。同じ種類が 2 回目以降なら second
MOODS = {"verse": ((0.30, 0.45), (0.65, 0.40)), "pre": ((0.45, 0.65), (0.40, 0.25)), "chorus": ((0.75, 0.85), (0.10, 0.10)),
         "bridge": ((0.30, 0.75), (0.65, 0.20)), "outro": ((0.45, 0.20), (0.40, 0.80))}
LATER = {"verse": ((0.45, 0.60), (0.40, 0.25)), "chorus": ((0.90, 1.00), (0.05, 0.05))}


def ease(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def moods_of(kinds: Sequence[str]) -> List[tuple]:
    """区間ごとの ((力の始まり, 終わり), (息の始まり, 終わり))。"""
    return [LATER[k] if k in LATER and k in kinds[:i] else MOODS.get(k, MOODS["verse"]) for i, k in enumerate(kinds)]


def scale_step(pitch: int, key: int, up: bool) -> int:
    """音階の隣の音まで何半音か。"""
    for d in (1, 2, 3):
        if (pitch + (d if up else -d) - key) % 12 in MAJOR:
            return d
    return 2


class Style:
    """times (曲頭からの秒) を渡すと、その時刻の音程の足し分 (半音)・声の張りの足し分・音量 (dB) を返す。"""

    def __init__(self, score: dict, kinds: Sequence[str], keys: Sequence[int], *, amount: float = 1.0, seed: int = 1,
                 whisper: Sequence[int] = (), beat: float = 0.545, starts: Optional[Sequence[float]] = None, often: float = 1.0, use: Sequence[str] = KINDS):
        """amount = 1 回ごとの深さ、often = しゃくり・こぶし・フォールを入れる頻度 (1 = 標準、1.5 で多め)、use = 使う飾り"""
        self.amount, self.whisper, self.often = amount, set(whisper), often
        rng = np.random.default_rng(seed)
        self.marks: List[dict] = []               # 何をどこに入れたか (数えるため、確かめるため)
        self.notes: List[dict] = []
        for k, (sec, kind, (power, air)) in enumerate(zip(score["sections"], kinds, moods_of(kinds))):
            for n in sec["notes"]:
                x = np.clip((n["start"] - sec["start"]) / max(1e-3, sec["end"] - sec["start"]), 0, 1)
                on_beat = ((n["start"] - (starts[k] if starts else sec["start"])) / beat) % 1.0
                self.notes.append({**n, "power": power[0] + (power[1] - power[0]) * x, "air": air[0] + (air[1] - air[0]) * x, "key": keys[k],
                                   "beat": min(on_beat, 1 - on_beat) < 0.12, "kind": kind})
        self.phrases: List[List[dict]] = []
        for n in self.notes:
            if self.phrases and n["start"] - self.phrases[-1][-1]["end"] < REST:
                self.phrases[-1].append(n)
            else:
                self.phrases.append([n])
        for ph, then in zip(self.phrases, self.phrases[1:] + [None]):
            self._phrase(ph, rng, then[0]["start"] - ph[-1]["end"] if then else 9.0)
        for n in self.notes:                      # どの飾りをどこに置くかの抽選は変えずに、使わないものだけを外す
            for kind in set(KINDS) - set(use):
                n.pop(kind, None)
        self.marks = [m for m in self.marks if m["kind"] in use]

    # ── どこで何をするか ──────────────────────────────────────────────
    def _phrase(self, ph: List[dict], rng, wait: float) -> None:
        """wait = このフレーズのあとの休み (秒)"""
        held = [n for n in ph if n["kana"] != "っ"]
        if not held:
            return
        peak = max(held, key=lambda n: n["pitch"] + 4 * min(1.0, n["end"] - n["start"]))
        a, z, m = ph[0]["start"], ph[-1]["end"], (peak["start"] + peak["end"]) / 2
        chance = lambda x: rng.random() < x * self.often  # noqa: E731
        ph[0]["phrase"] = {"start": a, "end": z, "peak": m}
        word = True
        for i, n in enumerate(ph):
            until = n.get("sung", n["end"])
            size, whole, p = until - n["start"], n["end"] - n["start"], n["power"]
            before, after = ph[i - 1] if i else None, ph[i + 1] if i + 1 < len(ph) else None
            n["word"], word = word, bool(n["word_end"])
            soft = n["line"] in self.whisper
            if size >= 0.42 and n["kana"] != "っ":
                n["vibrato"] = {"cents": (34 + 34 * p) * (0.6 if soft else 1.0) * rng.uniform(0.85, 1.15), "hz": 5.35 + 0.65 * p + rng.uniform(-0.15, 0.2),
                                "wait": min(0.30, max(0.12, (0.38 - 0.08 * p) * size)), "drift": rng.uniform(-0.25, 0.25)}
            leap = n["pitch"] - before["pitch"] if before else 0
            if n["kana"] not in "ーっ" and whole >= 0.24:
                if (i == 0 and chance(0.50 if p < 0.6 else 0.65)) or (leap >= 3 and chance(0.55)) or (n is peak and i and leap > 0 and chance(0.5)):
                    n["scoop"] = {"semitones": rng.uniform(1.1, 1.7) + (0.5 if i == 0 else 0.0) + 0.3 * p, "seconds": min(0.16, 0.42 * size) * rng.uniform(0.85, 1.1), "first": i == 0}
                elif i and n["word"] and leap >= 0 and len(n["phonemes"]) > 1 and n["phonemes"][0].split("/")[-1] in VOICELESS and chance(0.40):
                    n["scoop"] = {"semitones": rng.uniform(0.9, 1.4), "seconds": min(0.12, 0.38 * size), "first": True}      # 息の子音のあとは、少し下から入りやすい
            if "scoop" not in n and abs(leap) >= 2 and n["kana"] not in "ーっ" and whole >= 0.24:
                if chance(0.65):
                    n["over"] = float(np.sign(leap)) * rng.uniform(0.30, 0.65) * (0.7 + 0.5 * p)
                if leap > 0 and chance(0.5):
                    n["dip"] = rng.uniform(0.30, 0.60)
            if after is None and n["kana"] != "っ":
                n["tail"] = True
                more = float(np.clip(self.often - 1.0, 0.0, 1.0))                       # 多めに入れるときは、静かな区間や長い音にも広げる
                if p >= 0.55 - 0.15 * more and 0.24 <= size <= 1.2 + 0.8 * more and wait >= 0.35 - 0.13 * more and n["line"] not in self.whisper and chance(0.40):
                    n["fall"] = {"semitones": rng.uniform(2.2, 4.0), "seconds": min(0.20, 0.35 * size)}
            steps = {"semitones": scale_step(n["pitch"], n["key"], True), "back": scale_step(n["pitch"], n["key"], False), "seconds": 0.075}
            if after and p >= 0.4 and size >= 0.5 and -4 <= after["pitch"] - n["pitch"] <= -1 and chance(0.75):
                n["turn"] = {**steps, "at": until - 0.20}
            elif p >= 0.7 and size >= 0.75 and "scoop" not in n and n["kana"] not in "ーっ" and chance(0.5):
                n["turn"] = {**steps, "at": n["start"] + 0.11}
            for kind in ("vibrato", "scoop", "fall", "turn", "over"):
                if kind in n:
                    self.marks.append({"kind": kind, "at": round(n["start"], 2), "line": n["line"], "kana": n["kana"]})

    # ── 曲線 ─────────────────────────────────────────────────────────
    def pitch(self, times: np.ndarray, predicted: np.ndarray) -> np.ndarray:
        """音程の予測に、ビブラート・しゃくり・こぶし・フォールを足す。ビブラートの所では、予測の小さな揺れをならす。"""
        out, k = predicted.astype(np.float64).copy(), self.amount
        for n in self.notes:
            s, e = n["start"], n.get("sung", n["end"])
            if e < times[0] - 0.1 or s > times[-1] + 0.1:
                continue
            v = n.get("vibrato")
            if v:
                t = times - s - v["wait"]
                on = ease(t / RAMP) * ease((e - times) / 0.05)
                inside = (times >= s + v["wait"]) & (times <= e)
                if inside.sum() >= 4:
                    calm = 0.75 * on
                    middle = float(np.median(out[inside]))
                    middle = middle if abs(middle - n["pitch"]) < 0.5 else float(n["pitch"])
                    grow = 0.75 + 0.35 * np.clip(t / max(0.3, e - s - v["wait"]), 0, 1)
                    wave = np.sin(2 * np.pi * (v["hz"] * t + 0.5 * v["drift"] * t * t))
                    out = np.where(inside, out + calm * (middle - out) + k * on * grow * v["cents"] / 100 * wave, out)
            if "scoop" in n:
                c = n["scoop"]
                x = (times - s + 0.015) / c["seconds"]
                from_rest = 1.0 if c["first"] else ease((times - s + 0.055) / 0.05)      # 続けて歌う所では、前の音の終わりから滑らかに沈む
                out -= k * c["semitones"] * np.where((x > -0.6) & (x < 1), 1 - ease(x), 0.0) * from_rest
            if "over" in n:
                out += k * n["over"] * np.exp(-0.5 * ((times - s - 0.075) / 0.030) ** 2)
            if "dip" in n:
                out -= k * n["dip"] * np.exp(-0.5 * ((times - s + 0.060) / 0.025) ** 2)
            if "turn" in n:
                c = n["turn"]
                x = (times - c["at"]) / c["seconds"]
                out += k * (c["semitones"] * ease(x / 0.35) * ease((1.0 - x) / 0.35 + 0.15) * ((x > 0) & (x < 1.2)) - 0.45 * c["back"] * np.exp(-0.5 * ((x - 1.55) / 0.28) ** 2) * (times < e))
            if "fall" in n:
                c = n["fall"]
                x = (times - (e - c["seconds"])) / c["seconds"]
                out -= k * c["semitones"] * np.clip(x, 0, 1.35) ** 1.6 * (x > 0) * (times < e + 0.12)
        return out.astype(np.float32)

    def tension(self, times: np.ndarray) -> np.ndarray:
        """声の張りの足し分 (音源の単位)。静かな所は抜き、サビと高い音で張る。"""
        out = np.zeros(len(times))
        weight = np.zeros(len(times))
        for n in self.notes:
            on = ease((times - n["start"] + 0.06) / 0.08) * ease((n["end"] + 0.06 - times) / 0.08)
            value = 2.6 * (n["power"] - 0.55) + 0.10 * (n["pitch"] - 68) - (1.3 if n["line"] in self.whisper else 0.0)
            out += on * value
            weight += on
        return (self.amount * out / np.maximum(weight, 1.0)).astype(np.float32)

    def gain(self, times: np.ndarray) -> np.ndarray:
        """音量 (dB)。0 が、力を込めたフレーズの山。"""
        out, weight = np.zeros(len(times)), np.zeros(len(times)) + 1e-6
        for ph in self.phrases:
            c = ph[0].get("phrase")
            if not c or c["end"] < times[0] - 0.3 or c["start"] > times[-1] + 0.3:
                continue
            for i, n in enumerate(ph):
                s, e = n["start"], n.get("sung", n["end"])
                size = e - s
                on = ease((times - s + 0.05) / 0.07) * ease((e + 0.03 - times) / 0.06)
                rise, down = np.clip((c["peak"] - times) / max(0.3, c["peak"] - c["start"]), 0, 1), np.clip((times - c["peak"]) / max(0.3, c["end"] - c["peak"]), 0, 1)
                level = -3.2 * rise - 4.0 * down + (1.0 if n["word"] else 0.0) + (0.8 if n["beat"] else -0.6) + 0.16 * (n["pitch"] - 68)
                level = level - 7.0 * (1 - n["power"]) - (3.5 if n["line"] in self.whisper else 0.0)
                if size >= 0.42:
                    x = np.clip((times - s) / size, 0, 1)
                    level = level - 1.6 + 2.6 * np.sin(np.pi * np.clip(x / 1.15, 0, 1)) - 1.5 * x
                    v = n["vibrato"] if "vibrato" in n else None
                    if v:                                                      # ビブラートでは音量も少し揺れる
                        t = times - s - v["wait"]
                        level = level + 0.9 * ease(t / RAMP) * np.sin(2 * np.pi * (v["hz"] * t + 0.5 * v["drift"] * t * t) + 0.6)
                if n.get("tail"):
                    fade = min(0.28, 0.45 * size)
                    level = level - 9.0 * ease((times - (e - fade)) / fade) ** 1.3
                out += on * level
                weight += on
        flat = out / weight
        near = weight > 0.05
        if near.any():
            flat = np.interp(np.arange(len(times)), np.flatnonzero(near), flat[near])
        return (self.amount * flat).astype(np.float32)

    def summary(self) -> Dict[str, int]:
        return {k: sum(m["kind"] == k for m in self.marks) for k in ("vibrato", "scoop", "turn", "fall", "over")}
