"""日本語歌詞を歌唱モデルに渡す前に整える。

    - 助詞の は / へ / を を発音どおり わ / え / お に書き換える
      (YuE2 も ACE-Step も字面読みして「は」を ha と歌うことがある。Suno 向けに確立した表記ハックと同じ)
    - 算用数字をかな読みにする (「2026」→「にせんにじゅうろく」)
    - 任意で全文をひらがな化 (YuE2 向けの先行例) / ローマ字化 (ACE-Step はローマ字で改善の報告) する
    - 行ごとのモーラ数を数える (譜面の音符数と突き合わせて、音節が合わない節を事前に見つける)

形態素解析は janome (純 Python・辞書同梱)。助詞かどうかの品詞が要るので、ここでは janome に固定する。
正規化は「モデルに渡す文字列」にだけ掛け、元の歌詞は表示・記録用にそのまま残すこと。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import List, Optional

import jaconv

# タグだけの行。「[Chorus (x2)]」「[Chorus] (x2)」「[Verse 1][female vocal]」もタグとみなす (name は最初の括弧の中)。
# 「(愛してる) ずっと (愛してる)」のように、括弧の外にも文字のある行は歌う行。
SECTION_TAG = re.compile(
    r"^\s*(?:(?P<square>[\[［【])|[(（])(?P<name>(?(square)[^\]］】]*|[^)）]*))"
    r"(?(square)[\]］】](?:\s*(?:[\[［【][^\]］】]*[\]］】]|[(（][^)）]*[)）]))*|[)）])\s*$")
_REMARK = re.compile(r"\s*[(（][^)）]*[)）]")
DIGITS = re.compile(r"^[0-9０-９]+$")
PROLONG = "ー〜～"
SMALL_Y = set("ゃゅょ")
SMALL_VOWEL = set("ぁぃぅぇぉ")
# 小書き母音が直前のかなと 1 モーラになる組み合わせ (てぃ・でぃ・ふぁ・うぃ・しぇ・ちぇ・つぁ・いぇ など)。
COMBO_HEADS = set("てでとどふうゔしじちつい")


@lru_cache(maxsize=1)
def _tokenizer():
    from janome.tokenizer import Tokenizer
    return Tokenizer()


def reader_available() -> bool:
    """janome が読み込めるか (辞書同梱なので通常は入っていれば True)。"""
    try:
        _tokenizer()
        return True
    except Exception:  # noqa: BLE001
        return False


# ── 数字 ──────────────────────────────────────────────────────────────────
_DIGIT = ["", "いち", "に", "さん", "よん", "ご", "ろく", "なな", "はち", "きゅう"]
_THOUSANDS = {1: "せん", 3: "さんぜん", 8: "はっせん"}
_HUNDREDS = {1: "ひゃく", 3: "さんびゃく", 6: "ろっぴゃく", 8: "はっぴゃく"}
_UNITS = [("ちょう", 10 ** 12), ("おく", 10 ** 8), ("まん", 10 ** 4), ("", 1)]


def _read_under_10000(n: int) -> str:
    parts = []
    thousands, rem = divmod(n, 1000)
    hundreds, rem = divmod(rem, 100)
    tens, ones = divmod(rem, 10)
    if thousands:
        parts.append(_THOUSANDS.get(thousands, _DIGIT[thousands] + "せん"))
    if hundreds:
        parts.append(_HUNDREDS.get(hundreds, _DIGIT[hundreds] + "ひゃく"))
    if tens:
        parts.append("じゅう" if tens == 1 else _DIGIT[tens] + "じゅう")
    if ones:
        parts.append(_DIGIT[ones])
    return "".join(parts)


def number_to_kana(text: str) -> str:
    """算用数字の並びをかな読みにする。ゼロ始まりや 17 桁以上は 1 桁ずつ読む。"""
    digits = jaconv.z2h(text, kana=False, digit=True, ascii=False)
    if not digits.isdigit():
        return text
    if (len(digits) > 1 and digits[0] == "0") or len(digits) > 16:
        return "".join("ぜろ" if c == "0" else _DIGIT[int(c)] for c in digits)
    n = int(digits)
    if n == 0:
        return "ぜろ"
    parts = []
    for name, base in _UNITS:
        q, n = divmod(n, base)
        if q:
            chunk = "いち" if (q == 1 and base > 1) else _read_under_10000(q)
            parts.append(chunk + name)
    return "".join(parts)


# ── ローマ字 (ヘボン式) ─────────────────────────────────────────────────────
_ROMAJI = {
    "あ": "a", "い": "i", "う": "u", "え": "e", "お": "o",
    "か": "ka", "き": "ki", "く": "ku", "け": "ke", "こ": "ko",
    "さ": "sa", "し": "shi", "す": "su", "せ": "se", "そ": "so",
    "た": "ta", "ち": "chi", "つ": "tsu", "て": "te", "と": "to",
    "な": "na", "に": "ni", "ぬ": "nu", "ね": "ne", "の": "no",
    "は": "ha", "ひ": "hi", "ふ": "fu", "へ": "he", "ほ": "ho",
    "ま": "ma", "み": "mi", "む": "mu", "め": "me", "も": "mo",
    "や": "ya", "ゆ": "yu", "よ": "yo",
    "ら": "ra", "り": "ri", "る": "ru", "れ": "re", "ろ": "ro",
    "わ": "wa", "ゐ": "i", "ゑ": "e", "を": "o", "ん": "n",
    "が": "ga", "ぎ": "gi", "ぐ": "gu", "げ": "ge", "ご": "go",
    "ざ": "za", "じ": "ji", "ず": "zu", "ぜ": "ze", "ぞ": "zo",
    "だ": "da", "ぢ": "ji", "づ": "zu", "で": "de", "ど": "do",
    "ば": "ba", "び": "bi", "ぶ": "bu", "べ": "be", "ぼ": "bo",
    "ぱ": "pa", "ぴ": "pi", "ぷ": "pu", "ぺ": "pe", "ぽ": "po",
    "ゔ": "vu",
    "きゃ": "kya", "きゅ": "kyu", "きょ": "kyo", "しゃ": "sha", "しゅ": "shu", "しょ": "sho",
    "ちゃ": "cha", "ちゅ": "chu", "ちょ": "cho", "にゃ": "nya", "にゅ": "nyu", "にょ": "nyo",
    "ひゃ": "hya", "ひゅ": "hyu", "ひょ": "hyo", "みゃ": "mya", "みゅ": "myu", "みょ": "myo",
    "りゃ": "rya", "りゅ": "ryu", "りょ": "ryo", "ぎゃ": "gya", "ぎゅ": "gyu", "ぎょ": "gyo",
    "じゃ": "ja", "じゅ": "ju", "じょ": "jo", "ぢゃ": "ja", "ぢゅ": "ju", "ぢょ": "jo",
    "びゃ": "bya", "びゅ": "byu", "びょ": "byo", "ぴゃ": "pya", "ぴゅ": "pyu", "ぴょ": "pyo",
    "てぃ": "ti", "でぃ": "di", "とぅ": "tu", "どぅ": "du", "ふぁ": "fa", "ふぃ": "fi", "ふぇ": "fe", "ふぉ": "fo",
    "うぃ": "wi", "うぇ": "we", "うぉ": "wo", "ゔぁ": "va", "ゔぃ": "vi", "ゔぇ": "ve", "ゔぉ": "vo",
    "しぇ": "she", "じぇ": "je", "ちぇ": "che", "つぁ": "tsa", "つぃ": "tsi", "つぇ": "tse", "つぉ": "tso",
    "でゅ": "dyu", "てゅ": "tyu", "いぇ": "ye",
    "ぁ": "a", "ぃ": "i", "ぅ": "u", "ぇ": "e", "ぉ": "o", "ゃ": "ya", "ゅ": "yu", "ょ": "yo", "ゎ": "wa",
}
_VOWELS = "aeiou"


def kana_to_romaji(hira: str) -> str:
    """ひらがなをヘボン式ローマ字にする。かな以外の文字はそのまま通す。"""
    out: List[str] = []
    i = 0
    while i < len(hira):
        ch = hira[i]
        if ch == "っ":
            nxt = None
            if i + 1 < len(hira):
                nxt = _ROMAJI.get(hira[i + 1:i + 3]) or _ROMAJI.get(hira[i + 1:i + 2])
            if nxt and nxt[0] not in _VOWELS:
                out.append("t" if nxt.startswith("ch") else nxt[0])
            i += 1
            continue
        if ch in PROLONG:
            prev = out[-1] if out else ""
            if prev and prev[-1] in _VOWELS:
                out.append(prev[-1])
            i += 1
            continue
        if ch == "ん":
            nxt = _ROMAJI.get(hira[i + 1:i + 2], "") if i + 1 < len(hira) else ""
            out.append("n'" if nxt and nxt[0] in _VOWELS + "y" else "n")
            i += 1
            continue
        pair = hira[i:i + 2]
        if len(pair) == 2 and pair in _ROMAJI:
            out.append(_ROMAJI[pair])
            i += 2
            continue
        out.append(_ROMAJI.get(ch, ch))
        i += 1
    return "".join(out)


# ── モーラ ─────────────────────────────────────────────────────────────────
def count_morae(hira: str) -> int:
    """発音どおりのひらがな行のモーラ数。拗音・外来音の小書きは直前のかなと 1 モーラ、ー/っ/ん は各 1。"""
    count = 0
    prev = ""
    for ch in hira:
        if ch in SMALL_Y and prev:
            continue
        if ch in SMALL_VOWEL and prev in COMBO_HEADS:
            prev = ""
            continue
        if ch in PROLONG:
            if count:
                count += 1
            continue
        if "ぁ" <= ch <= "ゖ":
            count += 1
            prev = ch
            continue
        prev = ""
    return count


# ── 行の処理 ───────────────────────────────────────────────────────────────
@dataclass
class NormalizedLine:
    original: str
    text: str                       # モデルに渡す行
    kana: str                       # 発音どおりのひらがな (モーラ数の根拠)
    morae: int
    changes: List[str] = field(default_factory=list)


def _token_kana(surface: str, reading: Optional[str]) -> str:
    if reading and reading != "*":
        return jaconv.kata2hira(reading)
    # 未知語: かなはそのまま、英字・記号もそのまま (モーラ数には数えない)
    return jaconv.kata2hira(surface)


def process_line(line: str, *, particles: bool = True, numbers: bool = True,
                 kana: bool = False, romaji: bool = False) -> NormalizedLine:
    source = jaconv.h2z(line, kana=True, ascii=False, digit=False)
    pieces: List[str] = []
    kana_pieces: List[str] = []
    changes: List[str] = []
    for token in _tokenizer().tokenize(source):
        surface = token.surface
        pos = token.part_of_speech.split(",")[0]
        text = surface
        kana_piece = _token_kana(surface, token.reading)
        if numbers and DIGITS.match(surface):
            read = number_to_kana(surface)
            if read != surface:
                changes.append(f"{surface}→{read}")
                text = read
                kana_piece = read
        if particles and pos in ("助詞", "接続詞"):
            # 接続詞の「では」「または」「あるいは」も末尾の は は わ と読む。
            new = None
            if surface.endswith("は"):
                new = surface[:-1] + "わ"
            elif surface == "へ":
                new = "え"
            elif surface == "を":
                new = "お"
            if new and new != surface:
                changes.append(f"{surface}→{new}")
                text = new
                kana_piece = new
        if kana or romaji:
            text = kana_piece
        pieces.append(text)
        kana_pieces.append(kana_piece)
    kana_line = "".join(kana_pieces)
    if romaji:
        words = [kana_to_romaji(p) for p in pieces]
        text_line = " ".join(w for w in words if re.search(r"[A-Za-z0-9]", w))
    else:
        text_line = "".join(pieces)
    return NormalizedLine(original=line, text=text_line, kana=kana_line,
                          morae=count_morae(kana_line), changes=changes)


def to_kana_line(line: str) -> str:
    """行を発音どおりのひらがなにする (助詞は わ/え/お、数字はかな読み)。SVS 側の読み手の代替。"""
    return process_line(line, particles=True, numbers=True, kana=True).kana


@dataclass
class NormalizeResult:
    text: str
    lines: List[NormalizedLine]
    changes: List[str]


def normalize_lyrics(lyrics: str, *, particles: bool = True, numbers: bool = True,
                     kana: bool = False, romaji: bool = False) -> NormalizeResult:
    """歌詞全体を整える。セクションタグ行と空行はそのまま残す。"""
    out_lines: List[str] = []
    lines: List[NormalizedLine] = []
    changes: List[str] = []
    for raw in lyrics.replace("\r\n", "\n").split("\n"):
        if not raw.strip() or SECTION_TAG.match(raw):
            out_lines.append(raw)
            continue
        processed = process_line(raw, particles=particles, numbers=numbers, kana=kana, romaji=romaji)
        out_lines.append(processed.text)
        lines.append(processed)
        changes += processed.changes
    seen = set()
    unique = [c for c in changes if not (c in seen or seen.add(c))]
    return NormalizeResult(text="\n".join(out_lines), lines=lines, changes=unique)


# ── セクション ─────────────────────────────────────────────────────────────
@dataclass
class LyricSection:
    name: str                       # 正規化したセクション名 ("chorus" など。タグ無しは "")
    tag: str                        # 元のタグ行
    lines: List[NormalizedLine] = field(default_factory=list)

    @property
    def morae(self) -> int:
        return sum(line.morae for line in self.lines)


def section_label(name: str) -> str:
    """タグの名前から但し書きを除く。「Chorus (x2)」→「Chorus」。"""
    return _REMARK.sub("", name).strip() or name.strip()


def section_key(name: str) -> str:
    """'[Verse 1]' や '% pre-chorus' の名前部分を比較用に揃える (小文字、数字・空白・記号・但し書きを除く)。"""
    return re.sub(r"[\s\d_\-]+", "", section_label(name).lower())


def lyric_sections(lyrics: str) -> List[LyricSection]:
    sections: List[LyricSection] = []
    current = LyricSection(name="", tag="")
    for raw in lyrics.replace("\r\n", "\n").split("\n"):
        if not raw.strip():
            continue
        tag = SECTION_TAG.match(raw)
        if tag:
            if current.lines or current.tag:
                sections.append(current)
            current = LyricSection(name=section_key(tag.group("name")), tag=raw.strip())
            continue
        current.lines.append(process_line(raw))
    if current.lines or current.tag:
        sections.append(current)
    return sections
