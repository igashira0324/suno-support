"""歌詞をモーラ (1 音符で歌う単位) に分ける。

    歌詞 (漢字かな交じり)
      → 行に分ける ([Verse] などのタグと空行は捨てる)
      → 読み (発音どおりのかな)。漢字を含む行は pyopenjtalk に読ませる
      → モーラ列 (音源の辞書にある書記素へ最長一致で切る)

漢字の読みには pyopenjtalk (任意の依存) か、無ければ janome (lyrics_ja.py) を使う。どちらも無くても
ひらがな・カタカナだけの歌詞はそのまま歌える。かなだけの行は書かれたとおりに発音するので、助詞の
「は」「へ」を「わ」「え」と歌わせたいときはそう書く (漢字を含む行は読み手が発音形に直す)。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, List, Optional

import jaconv

SECTION_TAG = re.compile(r"^\s*[\[［(（【].*[\]］)）】]\s*$")
PROLONG_MARKS = "ー〜～"
# 歌わない記号。モーラの境界としてだけ働く。
IGNORED = set(" \t　、。，．,.!?！？・…‥「」『』（）()[]［］【】<>＜＞\"'’”“—―-－_/／:：;；♪♫☆★*＊~^`|")
SMALL_TO_LARGE = dict(zip("ぁぃぅぇぉゃゅょゎ", "あいうえおやゆよわ"))
VU_FALLBACK = {"ゔぁ": "ば", "ゔぃ": "び", "ゔぇ": "べ", "ゔぉ": "ぼ", "ゔ": "ぶ"}
# 歌では助詞の「を」を o と歌う (音源の辞書は w o)。
PHONEME_OVERRIDES = {"を": ["o"]}


class LyricsError(ValueError):
    """歌詞を歌える形に変換できない。メッセージはそのまま UI に出す。"""


@dataclass
class Mora:
    kana: str
    phonemes: List[str]


def split_lines(lyrics: str) -> List[str]:
    """歌う行だけを取り出す。"""
    return [line.strip() for line in lyrics.replace("\r\n", "\n").split("\n")
            if line.strip() and not SECTION_TAG.match(line)]


def _is_kana_only(text: str) -> bool:
    return all(ch in IGNORED or ch in PROLONG_MARKS or "ぁ" <= ch <= "ゖ"
               or "ァ" <= ch <= "ヺ" for ch in text)


def has_reader() -> bool:
    """漢字を読める (pyopenjtalk か janome が入っている) か。"""
    try:
        import pyopenjtalk  # noqa: F401
        return True
    except Exception:  # noqa: BLE001 - 未導入・辞書の読み込み失敗のどちらも「読めない」
        pass
    try:
        from lyrics_ja import reader_available
        return reader_available()
    except Exception:  # noqa: BLE001
        return False


def to_kana(line: str) -> str:
    """行を発音どおりのひらがなにする。"""
    line = jaconv.h2z(line, kana=True, ascii=False, digit=False)  # 半角カナ → 全角
    if not _is_kana_only(line):
        try:
            import pyopenjtalk
        except Exception as exc:  # noqa: BLE001
            try:
                from lyrics_ja import reader_available, to_kana_line
                if reader_available():
                    return to_kana_line(line)
            except Exception:  # noqa: BLE001 - janome も使えなければ従来どおり案内する
                pass
            # 読めない部分を、歌詞に出てくる順にそのまま示す (例: 「君」「隣」「世界」)。
            runs, current = [], ""
            for ch in line:
                if _is_kana_only(ch):
                    if current:
                        runs.append(current)
                    current = ""
                else:
                    current += ch
            if current:
                runs.append(current)
            unreadable = "".join(f"「{run}」" for run in list(dict.fromkeys(runs))[:5])
            raise LyricsError(
                f"漢字や英数字（{unreadable}）を読むには janome か pyopenjtalk が必要です。"
                "ひらがな・カタカナで入力するか、`pip install janome` を実行してください。"
            ) from exc
        line = pyopenjtalk.g2p(line, kana=True)
    return jaconv.kata2hira(line)


def to_morae(kana_line: str, phonemes_for: Callable[[str], Optional[List[str]]]) -> List[Mora]:
    """ひらがなの行をモーラ列にする。phonemes_for は音源の辞書 (書記素 → 音素)。"""
    morae: List[Mora] = []
    index = 0
    while index < len(kana_line):
        ch = kana_line[index]
        if ch in IGNORED:
            index += 1
            continue
        if ch in PROLONG_MARKS:
            # 伸ばし棒は直前の母音をもう 1 音符ぶん歌う。行頭など伸ばす相手が無ければ捨てる。
            if morae:
                morae.append(Mora("ー", [morae[-1].phonemes[-1]]))
            index += 1
            continue
        for length in (2, 1):
            chunk = kana_line[index: index + length]
            if len(chunk) < length:
                continue
            chunk = VU_FALLBACK.get(chunk, chunk)
            phonemes = PHONEME_OVERRIDES.get(chunk) or phonemes_for(chunk)
            if phonemes is None and length == 1 and chunk in SMALL_TO_LARGE:
                # 辞書に無い拗音 (うぃ 等) の小書きは、大きいかなとして 1 モーラで歌う。
                phonemes = phonemes_for(SMALL_TO_LARGE[chunk])
            if phonemes is not None:
                morae.append(Mora(kana_line[index: index + length], list(phonemes)))
                index += length
                break
        else:
            raise LyricsError(f"歌えない文字があります: 「{ch}」（行: {kana_line}）")
    return morae


def parse_lyrics(lyrics: str,
                 phonemes_for: Callable[[str], Optional[List[str]]]) -> List[List[Mora]]:
    """歌詞全体を「行ごとのモーラ列」にする。歌える行が無ければ LyricsError。"""
    lines = [to_morae(to_kana(line), phonemes_for) for line in split_lines(lyrics)]
    lines = [line for line in lines if line]
    if not lines:
        raise LyricsError("歌える歌詞がありません。")
    return lines
