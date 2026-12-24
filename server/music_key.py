"""曲の調の移り変わりを見る。

J-POP は最後のサビで半音上げることが多い。曲全体 (や冒頭 2 分) から調を 1 つだけ決めると、転調した後の
歌を前の調の音階へ丸めてしまい、伴奏と半音ずれる (2026-12-23 に検証曲で確認: G メジャー → 161 秒から
A♭ メジャー。転調後の区間では、伴奏の和音に合う音の割合が 0.5〜0.6 から 0.2 に落ちていた)。

平行調 (G メジャーと E マイナー) は使う音が同じなので、12 通りの「音階」で追いかけ、長短は後から決める。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import FrozenSet, List, Optional, Sequence, Tuple

import numpy as np

SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
FLAT = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
FLAT_KEYS = {5, 10, 3, 8, 1}      # この長調 (と平行短調) は♭で書く
MAJOR_STEPS, MINOR_STEPS = (0, 2, 4, 5, 7, 9, 11), (0, 2, 3, 5, 7, 8, 10)


def _profile(weights: Sequence[float], steps: Sequence[int]) -> np.ndarray:
    """調の型。Krumhansl の重み (主音や属音ほど大きい) に、「調の 7 音に入るか」を 7 割混ぜる。
    重みだけだと、7 音のうち 6 音が同じ 5 度隣の調とよく取り違える。調の分かる 33 曲で、誤りが 8 曲から 1 曲に減った (2026-12-24)。"""
    unit = lambda x: (x - x.mean()) / x.std()  # noqa: E731
    return 0.3 * unit(np.array(weights)) + 0.7 * unit(np.isin(np.arange(12), steps).astype(float))


MAJOR_PROFILE = _profile([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88], MAJOR_STEPS)
MINOR_PROFILE = _profile([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17], MINOR_STEPS)

WINDOW_SECONDS = 12.0      # 調を見る窓の幅。短いと、和音 1 つの響きを調と取り違える
STEP_SECONDS = 1.0
CHANGE_COST = 6.0          # 調を変えることの罰 (相関の差 × 秒)。属調への寄り道では変えない
REFINE_SECONDS = 10.0      # 変わり目をこの範囲で細かく探し直す


@dataclass(frozen=True)
class KeyRegion:
    start: float
    end: float
    tonic: int             # 0 = C
    mode: str              # "major" / "minor"

    @property
    def family(self) -> int:
        """同じ音を使う長調の主音 (E マイナー → G)。"""
        return self.tonic if self.mode == "major" else (self.tonic + 3) % 12

    @property
    def scale(self) -> FrozenSet[int]:
        return frozenset((self.family + step) % 12 for step in MAJOR_STEPS)

    @property
    def name(self) -> str:
        return f"{note_name(self.tonic, self.family)} {self.mode}"


def note_name(pitch: int, family: int) -> str:
    """その調での音名。A♭ メジャーなら「G#」でなく「Ab」(ACE-Step の手本も、この綴りで調を書いている)。"""
    return (FLAT if family in FLAT_KEYS else SHARP)[pitch % 12]


def read_key(name: Optional[str]) -> Optional[Tuple[int, str]]:
    """「Ab major」「F♯ minor」→ (主音, 長短)。読めなければ None。"""
    m = re.fullmatch(r"\s*([A-G])([#♯b♭]?)\s+(major|minor)\s*", name or "")
    return ((SHARP.index(m[1]) + {"#": 1, "♯": 1, "b": -1, "♭": -1, "": 0}[m[2]]) % 12, m[3]) if m else None


def _fits(chroma: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """クロマの平均 (12 × 時刻) が、12 の音階それぞれの長調・短調 (平行調) の型にどれだけ合うか (相関、音階 × 時刻)。"""
    unit = lambda x: (x - x.mean(0)) / (np.linalg.norm(x - x.mean(0), axis=0) + 1e-9)  # noqa: E731
    heard = unit(chroma)
    major, minor = (unit(np.stack([np.roll(profile, k + shift) for k in range(12)], axis=1)).T
                    for profile, shift in ((MAJOR_PROFILE, 0), (MINOR_PROFILE, 9)))
    return major @ heard, minor @ heard


def _label(chroma: np.ndarray, family: int) -> tuple:
    """音階が決まった区間の、主音と長短。"""
    major, minor = _fits(chroma[:, None])
    return (family, "major") if major[family, 0] >= minor[family, 0] else ((family + 9) % 12, "minor")


def key_regions(chroma: np.ndarray, frame_seconds: float, beats: Optional[Sequence[float]] = None) -> List[KeyRegion]:
    """クロマ (12 × フレーム) から、調の移り変わりを時刻順に返す。転調の無い曲では 1 つだけ。"""
    frames = chroma.shape[1]
    duration = frames * frame_seconds
    chroma = np.nan_to_num(chroma)
    total = np.concatenate([np.zeros((12, 1)), np.cumsum(chroma, axis=1)], axis=1)
    centres = np.arange(STEP_SECONDS / 2, max(duration, STEP_SECONDS), STEP_SECONDS)
    a = np.clip((centres - WINDOW_SECONDS / 2) / frame_seconds, 0, max(0, frames - 1)).astype(int)
    b = np.clip((centres + WINDOW_SECONDS / 2) / frame_seconds, a + 1, frames).astype(int)
    scores = np.maximum(*_fits((total[:, b] - total[:, a]) / (b - a))) * STEP_SECONDS

    best, back = scores[:, 0].copy(), np.zeros(scores.shape, dtype=int)
    for t in range(1, scores.shape[1]):
        leader = int(np.argmax(best))
        stay = best >= best[leader] - CHANGE_COST
        back[:, t] = np.where(stay, np.arange(12), leader)
        best = np.where(stay, best, best[leader] - CHANGE_COST) + scores[:, t]
    path = [int(np.argmax(best))]
    for t in range(scores.shape[1] - 1, 0, -1):
        path.append(int(back[path[-1], t]))
    path.reverse()

    families, edges = [path[0]], [0.0]
    for t in range(1, len(path)):
        if path[t] != path[t - 1]:
            families.append(path[t])
            edges.append(_refine(chroma, frame_seconds, t * STEP_SECONDS, path[t - 1], path[t],
                                 edges[-1], duration, beats))
    edges.append(duration)
    regions = []
    for family, a, b in zip(families, edges, edges[1:]):
        i, j = int(a / frame_seconds), max(int(b / frame_seconds), int(a / frame_seconds) + 1)
        tonic, mode = _label((total[:, min(j, frames)] - total[:, min(i, frames - 1)]), family)
        regions.append(KeyRegion(float(a), float(b), tonic, mode))
    return regions


def _refine(chroma: np.ndarray, frame_seconds: float, coarse: float, old: int, new: int,
            floor: float, duration: float, beats: Optional[Sequence[float]]) -> float:
    """変わり目を、2 つの音階のどちらに合うかがもっともよく分かれる時刻 (拍があれば拍の頭) に置き直す。"""
    low = max(floor + 1.0, coarse - REFINE_SECONDS)
    high = min(duration, coarse + REFINE_SECONDS)
    a, b = int(low / frame_seconds), min(int(high / frame_seconds), chroma.shape[1])
    if b - a < 4:
        return coarse
    part = chroma[:, a:b] / (chroma[:, a:b].sum(0, keepdims=True) + 1e-9)
    in_old = part[[(old + s) % 12 for s in MAJOR_STEPS]].sum(0)
    in_new = part[[(new + s) % 12 for s in MAJOR_STEPS]].sum(0)
    gain = np.concatenate([[0.0], np.cumsum(in_old - in_new)])     # 変わり目より前は古い調に合うほどよい
    times = low + np.arange(len(gain)) * frame_seconds
    if beats is not None and len(beats):
        inside = [t for t in beats if low <= t <= high]
        if inside:
            at = [int(np.clip((t - low) / frame_seconds, 0, len(gain) - 1)) for t in inside]
            return float(inside[int(np.argmax(gain[at]))])
    return float(times[int(np.argmax(gain))])


def region_at(regions: Sequence[KeyRegion], time: float) -> KeyRegion:
    for region in regions:
        if time < region.end:
            return region
    return regions[-1]


def region_between(regions: Sequence[KeyRegion], start: float, end: float) -> KeyRegion:
    """start〜end 秒でいちばん長く続く調。"""
    return max(regions, key=lambda r: min(end, r.end) - max(start, r.start))


def steps_between(old: KeyRegion, new: KeyRegion) -> int:
    """old の旋律を new で歌うときに動かす半音の数 (-5〜6)。平行調どうしは 0。"""
    return (new.family - old.family + 5) % 12 - 5


def regions_of_file(path, beats: Optional[Sequence[float]] = None) -> List[KeyRegion]:
    import librosa

    hop, sr = 512, 22050
    y, _ = librosa.load(str(path), sr=sr, mono=True)
    return key_regions(librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=hop), hop / sr, beats)
