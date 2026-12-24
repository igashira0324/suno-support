"""歌付与 (ACE-Step lego) のテイクを自動で採点する。

lego は種によって結果が大きく変わる。2026-11-15 に 40 秒のインスト 1 曲・歌詞 8 行で測ったところ
(歌声ステムを Whisper large-v3-turbo で書き起こし、歌詞のかなの半分以上が一致したテイクの数):
    漢字かな交じりの歌詞   12 種のうち 2 本
    ひらがなの歌詞         12 種のうち 7 本
残りは歌の代わりに伴奏を鳴らしたり、ほとんど歌わなかったりした。ステップ数 (32/50)、CFG (4/7/10)、
伴奏への追従 (0.5/0.8/1.0)、キャプション、セクションタグは 6 種で比べて当たりの数が変わらなかった。
そこで複数テイクを作って良いものを選ぶ。1 テイクの生成は 40 秒の曲で 12 秒ほど (RTX 3060)。
このモジュールの採点 (Whisper small) と上の turbo での一致率の相関は 24 テイクで 0.97。

採点に使うもの:
    lyric_coverage   歌声ステムを Whisper で書き起こし、歌詞のかな文字のうち一致した割合 (0〜1)
    extra_words      書き起こしのうち歌詞に無かった分の量 (歌詞の長さとの比)。点数には入れず、選ぶときに少し引く
    matched_lines    歌詞の行のうち、歌われた位置が見つかった行数
    bleed_db         生成物のうち歌以外の成分の大きさ (歌声比, dB)。lego は歌だけを出すのが正常で、
                     ここが大きいテイクは「歌トラック」ではなく曲を作り直している
    sung_fraction    歌声ステムに音が入っている時間の割合

点数は lyric_coverage を基本に、伴奏を鳴らしたテイクを 0.75 倍 (分離で歌声が荒れるので、同じくらい
歌えているなら歌だけのテイクを優先する)、ほとんど歌っていないテイクを半分にする。
歌詞が無い (ハミングなど) ときは sung_fraction で比べる。
"""
from __future__ import annotations

import difflib
import logging
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

logger = logging.getLogger("SunoArchitect.TakeScoring")

BLEED_LIMIT_DB = -12.0        # これより歌以外が大きいテイクは「伴奏を鳴らした」とみなす
MIN_SUNG_FRACTION = 0.25      # これより歌っている時間が短いテイクは「ほとんど歌っていない」とみなす
SILENCE_DBFS = -45.0          # 歌声ステムのこの大きさ未満のフレームは無音扱い
BLEED_FLOOR_DB = -40.0        # 電力の引き算で測れる下限 (これ以下は「混入なし」で同じ扱い)
BLEED_CEIL_DB = 20.0          # 上限 (これ以上は「歌がほぼ無い」で同じ扱い)
EDGE_SECONDS = 0.08           # ステムの端のこの長さを見て、歌が鳴ったまま切れていないか調べる
EDGE_LOUD_DBFS = -35.0
MANY_EXTRA_WORDS = 0.5        # 歌詞に無い言葉がこれより多い (歌詞の長さとの比) テイクには印を付ける
NO_VOCAL_FRACTION = 0.03      # これより歌っている時間が短いテイクは「歌なし」として 0 点
ANALYSIS_SR = 22050
_LATIN_ONLY = re.compile(r"[^a-z0-9]")


@dataclass
class TakeScore:
    score: float
    lyric_coverage: Optional[float]
    matched_lines: Optional[int]
    total_lines: Optional[int]
    bleed_db: float
    sung_fraction: float
    extra_words: Optional[float] = None
    heard: str = ""
    flags: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        for key in ("score", "lyric_coverage", "sung_fraction", "extra_words"):
            if data[key] is not None:
                data[key] = round(float(data[key]), 3)
        data["bleed_db"] = round(float(self.bleed_db), 1)
        return data


def _power(audio: np.ndarray) -> float:
    return float(np.mean(np.square(audio, dtype=np.float64))) if audio.size else 0.0


def measure_bleed_db(raw_path: Path, vocal_path: Path) -> float:
    """生成物から歌声ステムを除いた残りの大きさ (歌声比, dB)。

    波形の引き算ではなく電力の引き算で測るので、MP3 の先頭遅延などで数ミリ秒ずれていても変わらない。
    """
    import librosa

    raw, _ = librosa.load(str(raw_path), sr=ANALYSIS_SR, mono=True)
    vocal, _ = librosa.load(str(vocal_path), sr=ANALYSIS_SR, mono=True)
    n = min(len(raw), len(vocal))
    p_raw, p_vocal = _power(raw[:n]), _power(vocal[:n])
    if p_vocal <= 1e-12:
        return BLEED_CEIL_DB if p_raw > 1e-12 else BLEED_FLOOR_DB
    rest = max(p_raw - p_vocal, 0.0)
    if rest <= 0.0:
        return BLEED_FLOOR_DB
    # 歌声ステムがほぼ無音のテイクは比が発散する (3 分の検証で +66 dB)。上限で止める。
    return min(BLEED_CEIL_DB, max(BLEED_FLOOR_DB, 10.0 * float(np.log10(rest / p_vocal))))


def measure_sung_fraction(vocal_path: Path) -> float:
    import librosa

    vocal, _ = librosa.load(str(vocal_path), sr=ANALYSIS_SR, mono=True)
    if not vocal.size:
        return 0.0
    rms = librosa.feature.rms(y=vocal, frame_length=2048, hop_length=512)[0]
    return float(np.mean(20.0 * np.log10(rms + 1e-9) > SILENCE_DBFS))


def _normalize(text: str, japanese: bool) -> str:
    if japanese:
        from vocal_align import _kana
        return _kana(text)
    return _LATIN_ONLY.sub("", text.lower())


def measure_lyrics(vocal_path: Path, lyrics: str, language: str) -> Dict[str, Any]:
    """歌声ステムを書き起こして歌詞と比べる。歌詞が空なら空の辞書。"""
    from lyrics_ja import SECTION_TAG

    lines = [ln.strip() for ln in lyrics.replace("\r\n", "\n").split("\n")
             if ln.strip() and not SECTION_TAG.match(ln)]
    if not lines:
        return {}
    japanese = (language or "").lower().startswith("ja")
    from vocal_align import lyric_lines, match_lines_global, whisper_words_cached

    # 書き起こしはステムの隣にキャッシュする (下歌テイクの行の時刻を区間の位置決めに使い回す)。
    words = whisper_words_cached(vocal_path, language=(language or None))
    heard_text = "".join(w.text for w in words)
    heard = _normalize(heard_text, japanese)
    target = "".join(_normalize(ln, japanese) for ln in lines)
    if not target:
        return {}
    same = sum(b.size for b in difflib.SequenceMatcher(None, target, heard, autojunk=False).get_matching_blocks())
    # 日本語の歌詞の中の英語は target に入らないが、Whisper がカタカナで書くと heard には入る。そのぶんは余計な言葉に数えない。
    english = len(re.findall(r"[A-Za-z]", "".join(lines))) if japanese else 0
    matched: Optional[int] = None
    total: Optional[int] = None
    if japanese:
        parsed = lyric_lines(lyrics)
        total = len(parsed)
        matched = len(match_lines_global(parsed, words))
    return {"lyric_coverage": same / len(target), "extra_words": max(0, len(heard) - same - english) / len(target),
            "matched_lines": matched, "total_lines": total, "heard": heard_text[:400]}


def measure_edges(vocal_path: Path) -> List[str]:
    """ステムの先頭・末尾で歌が鳴ったままなら 'cut_start' / 'cut_end' (区間の継ぎ目で声が切れる)。"""
    import librosa

    vocal, sr = librosa.load(str(vocal_path), sr=ANALYSIS_SR, mono=True)
    n = int(EDGE_SECONDS * sr)
    if vocal.size < 4 * n:
        return []
    def level(x: np.ndarray) -> float:
        return 10.0 * float(np.log10(_power(x) + 1e-12))
    flags = []
    if level(vocal[:n]) > EDGE_LOUD_DBFS:
        flags.append("cut_start")
    if level(vocal[-n:]) > EDGE_LOUD_DBFS:
        flags.append("cut_end")
    return flags


_SCALES = {"major": (0, 2, 4, 5, 7, 9, 11), "minor": (0, 2, 3, 5, 7, 8, 10)}


def measure_in_key(vocal_path: Path, key_scale: Optional[str]) -> Optional[float]:
    """歌の音高のうち、曲の調の音階に乗っている割合 (0〜1)。調が分からなければ None。

    選別には使わない目安: 2026-11-15 の 40 秒の実験では、歌詞を歌えたテイク (18 本) も歌えなかった
    テイク (59 本) も中央値 0.89 で差が無かった (lego の歌は出来に関係なく調には乗る)。
    32 秒のステムで約 5 秒かかるので、ミックスに使うテイクにだけ測る。
    """
    import librosa
    from music_key import read_key

    key = read_key(key_scale)
    if key is None:
        return None
    allowed = {(key[0] + step) % 12 for step in _SCALES[key[1]]}
    vocal, _ = librosa.load(str(vocal_path), sr=16000, mono=True)
    f0, voiced, _ = librosa.pyin(vocal, fmin=80, fmax=1000, sr=16000, frame_length=1024)
    pitches = f0[voiced & ~np.isnan(f0)]
    if len(pitches) < 50:
        return None
    classes = np.round(librosa.hz_to_midi(pitches)).astype(int) % 12
    return float(np.mean([c in allowed for c in classes]))


def score_take(raw_path: Path, vocal_path: Path, lyrics: str, language: str = "ja") -> TakeScore:
    return score_stem(vocal_path, lyrics, language, measure_bleed_db(raw_path, vocal_path))


def score_stem(vocal_path: Path, lyrics: str, language: str, bleed_db: float) -> TakeScore:
    """歌声ステムだけから採点する。bleed_db は生成物と比べて測った値を渡す。"""
    sung = measure_sung_fraction(vocal_path)
    lyric: Dict[str, Any] = {}
    try:
        lyric = measure_lyrics(vocal_path, lyrics, language)
    except Exception as exc:  # noqa: BLE001 - 書き起こせなくても残りの指標で選べる
        logger.warning(f"Lyric scoring failed for {vocal_path.name}: {exc}")
    coverage = lyric.get("lyric_coverage")
    score = float(coverage) if coverage is not None else float(sung)
    flags: List[str] = []
    if bleed_db > BLEED_LIMIT_DB:
        flags.append("accompaniment")
        score *= 0.75
    if sung < NO_VOCAL_FRACTION:
        flags = ["no_vocal"]
        score = 0.0
    elif sung < MIN_SUNG_FRACTION:
        flags.append("barely_sung")
        score *= 0.5
    if "no_vocal" not in flags:
        flags += measure_edges(vocal_path)
    if (lyric.get("extra_words") or 0.0) > MANY_EXTRA_WORDS:
        flags.append("extra_words")
    return TakeScore(score=score, lyric_coverage=coverage, extra_words=lyric.get("extra_words"), matched_lines=lyric.get("matched_lines"),
                     total_lines=lyric.get("total_lines"), bleed_db=bleed_db, sung_fraction=sung,
                     heard=lyric.get("heard", ""), flags=flags)
