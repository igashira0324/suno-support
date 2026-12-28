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
from typing import Iterator, List, Optional, Tuple

import jaconv

# タグだけの行。「[Chorus (x2)]」「[Chorus] (x2)」「[Verse 1][female vocal]」もタグとみなす (name は最初の括弧の中)。
# 「(愛してる) ずっと (愛してる)」のように、括弧の外にも文字のある行は歌う行。
SECTION_TAG = re.compile(
    r"^\s*(?:(?P<square>[\[［【])|[(（])(?P<name>(?(square)[^\]］】]*|[^)）]*))"
    r"(?(square)[\]］】](?:\s*(?:[\[［【][^\]］】]*[\]］】]|[(（][^)）]*[)）]))*|[)）])\s*$")
_REMARK = re.compile(r"\s*[(（][^)）]*[)）]")
DIGITS = re.compile(r"^[0-9０-９]+$")
NOT_KANA = re.compile(r"[^ぁ-ゖー]")
_KANJI = re.compile(r"[一-龠々〆ヶ]")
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


# ── 読み ───────────────────────────────────────────────────────────────────
# 歌詞によく出るのに、辞書 (janome の IPADIC) が、ふつうと違う読みを選ぶ言葉。歌詞の言葉 1,400 ほどを読ませて見つけた (2026-12-25)。
# 語の切れ目に合うときだけ使うので、一人前や十一人の「一人」には効かない。どちらとも読めるもの (故郷・明日・一片・開いた) は、辞書のまま。
USUAL = dict(pair.split("=") for pair in """
    一人=ひとり 二人=ふたり 1人=ひとり 2人=ふたり １人=ひとり ２人=ふたり 一歩=いっぽ 三歩=さんぽ 十歩=じゅっぽ 一本=いっぽん 三本=さんぼん 一本道=いっぽんみち
    一杯=いっぱい 一回=いっかい 一匹=いっぴき 一通=いっつう 一冊=いっさつ 一分=いっぷん 一週間=いっしゅうかん 一千=いっせん 四時=よじ 九時=くじ
    一粒=ひとつぶ 二粒=ふたつぶ 一雫=ひとしずく 一握り=ひとにぎり 一振り=ひとふり 一声=ひとこえ 一目=ひとめ 一途=いちず
    一晩=ひとばん 二晩=ふたばん 三晩=みばん 一晩中=ひとばんじゅう 一日中=いちにちじゅう 二十歳=はたち 十六夜=いざよい
    二日=ふつか 三日=みっか 四日=よっか 五日=いつか 六日=むいか 七日=なのか 八日=ようか 九日=ここのか 十日=とおか 二十日=はつか 明後日=あさって
    二日間=ふつかかん 三日間=みっかかん 七日間=なのかかん
    何の=なんの 何て=なんて 何だ=なんだ 何だっ=なんだっ 何だって=なんだって 何だろ=なんだろ 何な=なんな 何です=なんです 何でしょ=なんでしょ 何でも=なんでも 何という=なんという
    何時だって=いつだって 何色=なにいろ
    傍=そば 他=ほか 目=め 目と目=めとめ 我=われ 我等=われら 罰=ばつ 獣=けもの 身体=からだ 貴女=あなた 荒野=こうや 稲妻=いなずま 大海原=おおうなばら 生き様=いきざま 憂い=うれい
    体中=からだじゅう 身体中=からだじゅう 街中=まちじゅう 日本中=にほんじゅう 部屋中=へやじゅう
    春風=はるかぜ 夜風=よかぜ 雨音=あまおと 粉雪=こなゆき 鈍色=にびいろ
    神々=かみがみ 花々=はなばな 星々=ほしぼし 隅々=すみずみ 昔々=むかしむかし 軽々=かるがる 高々=たかだか 延々=えんえん 嫌々=いやいや
    その間=そのあいだ この間=このあいだ 瞬く間=またたくま 知らぬ間=しらぬま 見る間=みるま 寝る間=ねるま なす術=なすすべ 為す術=なすすべ 成す術=なすすべ
    此の=この 其の=その 此れ=これ 其れ=それ 其処=そこ 此方=こちら 其方=そちら
    居る=いる 居れ=いれ 居ら=いら 挑め=いどめ 碧い=あおい 碧く=あおく 碧の=あおの 朱い=あかい 朱く=あかく
    愛おしい=いとおしい 愛おしく=いとおしく 愛おしさ=いとおしさ 愛おしかっ=いとおしかっ 癒や=いや 癒やし=いやし 癒やす=いやす 労わる=いたわる 労わり=いたわり 労わっ=いたわっ
    失くし=なくし 失くす=なくす 失くさ=なくさ 失くせ=なくせ 失くそ=なくそ 預け=あずけ 抱き寄せ=だきよせ 抱き合=だきあ 抱き合う=だきあう 抱き合っ=だきあっ 抱き合い=だきあい
    手繰り寄せ=たぐりよせ 仄暗い=ほのぐらい 薄紅=うすべに 識る=しる 識ら=しら 識っ=しっ 堕とす=おとす 堕とし=おとし 摑む=つかむ 摑ん=つかん 摑め=つかめ 燈す=ともす 燈し=ともし
    騒めき=ざわめき 騒めく=ざわめく 煌く=きらめく 煌き=きらめき 燦めく=きらめく 燦めき=きらめき 揺蕩う=たゆたう 揺蕩い=たゆたい 揺蕩って=たゆたって 流離う=さすらう 流離い=さすらい 流離って=さすらって
    千切れ=ちぎれ 千切れる=ちぎれる 千切って=ちぎって 千切った=ちぎった 千切る=ちぎる
    彷徨う=さまよう 彷徨い=さまよい 彷徨っ=さまよっ 彷徨って=さまよって 彷徨おう=さまよおう 彷徨え=さまよえ 彷徨える=さまよえる 彷徨わ=さまよわ
    遥かな=はるかな 遙か=はるか 遙かな=はるかな 遙かに=はるかに 煌びやかな=きらびやかな 煌びやかに=きらびやかに 常しえ=とこしえ 泡沫=うたかた
    露=つゆ 幸=さち 琴=こと 刃=やいば 燈=ともしび 夏空=なつぞら 木の下=きのした 夜の森=よるのもり 今世=こんせ
    愛で=あいで 目と=めと 傷も=きずも 実が=みが 今風=いまかぜ 今光=いまひかり 側が=そばが
""".split())
# 品詞で読みが変わる 1 文字の名詞。ほかの語の後ろに付くとき (窓側・召喚術) は、辞書の読みでよい
USUAL_NOUN = {("側", "一般"): "そば", ("間", "一般"): "あいだ", ("角", "一般"): "かど", ("術", "一般"): "すべ", ("土", "一般"): "つち",
              ("額", "一般"): "ひたい", ("度", "一般"): "たび", ("色", "接尾"): "いろ", ("都", "一般"): "みやこ", ("角", "自立"): "かど"}
# 前の言葉とつながって別の読みになる 1 文字の名詞 (無人島・宇宙船・外国人)。「いつか風が」のように、つながらない言葉のあとでは、ひとりで立つときの読み。
# 1 文字の名詞 150 ほどを、いろいろな言葉と助詞のあいだに置いて読ませ、並びで変わるものを拾った (2026-12-27)
ALONE = dict(pair.split("=") for pair in """
    風=かぜ 人=ひと 時=とき 日=ひ 年=とし 声=こえ 道=みち 街=まち 星=ほし 島=しま 国=くに 川=かわ 船=ふね 旅=たび 炎=ほのお 罪=つみ 力=ちから 種=たね
    橋=はし 車=くるま 紙=かみ 筆=ふで 話=はなし 顔=かお 末=すえ 岸=きし 石=いし 山=やま 城=しろ 峰=みね 心=こころ 手=て 神=かみ 光=ひかり 港=みなと 友=とも 側=そば
    音=おと 歌=うた 雨=あめ 水=みず 土=つち 骨=ほね 羽=はね 波=なみ 都=みやこ 角=かど
""".split())
SEPARATE = {"ひとり", "ふたり", "一人", "二人", "誰か", "何か"}      # 名詞でも、すぐあとの名詞とつながらない言葉
ONE_WORD = {"世紀", "大会", "シーズン", "学期", "年度", "期", "作"}   # 「今」を「こん」と読む相手
ALSO = {"永遠": ("とわ",)}                                                # 辞書に無い、歌での読み
GO = re.compile(r"^[いゆ][くこけ]る?$")                                      # 「いく」と「ゆく」は、同じ言葉の 2 つの形
NOT_NAMES = {"未来", "真実", "大空", "朝日", "美空", "千里", "光輝"}  # 人の名前にもなるが、歌ではふつうの言葉


def _token_kana(surface: str, reading: Optional[str]) -> str:
    if reading and reading != "*":
        return jaconv.kata2hira(reading)
    # 未知語: かなはそのまま、英字・記号もそのまま (モーラ数には数えない)
    return jaconv.kata2hira(surface)


def _beside(before: Optional[Tuple[str, str, List[str]]], surface: str, kana: str, pos: List[str], after: str) -> str:
    """前後の言葉で決まる読み。before = 前の語 (語, 読み, 品詞)、after = 次の語。

    辞書は「強い君」「明日君に」の君を人名のあとの「くん」、「今夢を」の今を「こん」、「いつか風が」の風を「ふう」と読む。
    """
    if surface == "君" and kana == "くん":
        named = before is not None and before[2][2:3] == ["人名"] and re.fullmatch(r"[一-龠々ァ-ヶー]{2,}", before[0]) and before[0] not in NOT_NAMES
        return kana if named else "きみ"
    if surface == "今" and kana == "こん":
        return kana if after in ONE_WORD else "いま"
    if surface in ALONE and pos[1] == "接尾" and before is not None:
        apart = before[2][0] in ("副詞", "形容詞", "動詞", "助動詞", "連体詞", "接続詞", "感動詞", "助詞") or "副詞可能" in before[2] or before[0] in SEPARATE
        return ALONE[surface] if apart else kana
    return kana


def _words(line: str) -> List[Tuple[str, str, str]]:
    """行を (語, 読み, 品詞) に分ける。USUAL の言葉は、何語かに割れていても 1 語にまとめる。"""
    tokens = [(t.surface, _token_kana(t.surface, t.reading), t.part_of_speech.split(",")) for t in _tokenizer().tokenize(line)]
    out: List[Tuple[str, str, str]] = []
    before: Optional[Tuple[str, str, List[str]]] = None
    i = 0
    while i < len(tokens):
        surface, kana, pos = tokens[i]
        size = 0 if i and tokens[i - 1][2][1] == "数" else 3           # 数の続き (十一人の「一人」、三度の「度」) は、別の言葉
        while size and "".join(t[0] for t in tokens[i:i + size]) not in USUAL:
            size -= 1
        if size:
            surface = "".join(t[0] for t in tokens[i:i + size])
            out.append((surface, USUAL[surface], "名詞"))
            pos = pos if size == 1 else ["名詞", "", ""]
        else:
            if surface == "後" and (kana == "のち" or not out or out[-1][2] != "名詞"):      # 三日後・卒業後は「ご」
                kana = "あと"
            kana = _beside(before, surface, kana, pos, tokens[i + 1][0] if i + 1 < len(tokens) else "")
            out.append((surface, USUAL_NOUN.get((surface, pos[1]), kana), pos[0]))
        before = (surface, out[-1][1], pos)
        i += max(1, size)
    return out


# ── 行の処理 ───────────────────────────────────────────────────────────────
@dataclass
class NormalizedLine:
    original: str
    text: str                       # モデルに渡す行
    kana: str                       # 発音どおりのひらがな (モーラ数の根拠)
    morae: int
    changes: List[str] = field(default_factory=list)


def _spoken(line: str, particles: bool = True, numbers: bool = True) -> Iterator[Tuple[str, str, str]]:
    """行の語ごとに (語, 発音どおりに書き直した語, そのかな)。書き直すのは、助詞の は・へ・を と数字。"""
    for surface, kana, pos in _words(jaconv.h2z(line, kana=True, ascii=False, digit=False)):
        new = None
        if numbers and surface[:1].isdigit():
            new = number_to_kana(surface) if DIGITS.match(surface) else kana          # 2人 → ふたり
        elif particles and pos in ("助詞", "接続詞"):                                    # 接続詞の「では」「または」「あるいは」も、終わりの は は わ と読む
            new = surface[:-1] + "わ" if surface.endswith("は") else {"へ": "え", "を": "お"}.get(surface)
        yield surface, new or surface, new or kana


@lru_cache(maxsize=None)
def _in_dictionary(surface: str) -> Tuple[str, ...]:
    """漢字の語の、辞書にある読みの全部 (人や土地の名前は除く)。"""
    if not _KANJI.search(surface):
        return ()
    words = _tokenizer()
    found = [words.sys_dic.lookup_extra(entry[0]) for entry in words.sys_dic.lookup(surface.encode("utf-8"), words.matcher) if entry[1] == surface]
    return (*(jaconv.kata2hira(reading) for pos, _, _, _, reading, _ in found if "固有名詞" not in pos), *ALSO.get(surface, ()))


def readings(line: str) -> List[Tuple[str, ...]]:
    """行の語ごとの、読みの候補 (かなだけ)。はじめが、いつもの読み。

    聞き取った文を、歌詞と比べるときに使う。書いた文からは音が 1 つに決まらず (灯 = とう・あかり、永久 = えいきゅう・とわ、「ではし」の は = わ・は)、
    1 つに決めて比べると、正しく歌った行が誤りに見える。
    """
    out = []
    for surface, _, usual in _spoken(line):
        ways = [usual, *_in_dictionary(surface)]
        if not NOT_KANA.search(surface):
            ways += [surface, *({"い": "ゆ", "ゆ": "い"}[surface[0]] + surface[1:] for _ in GO.finditer(surface))]
        out.append(tuple(dict.fromkeys(NOT_KANA.sub("", kana) for kana in ways)))
    return out


def process_line(line: str, *, particles: bool = True, numbers: bool = True,
                 kana: bool = False, romaji: bool = False) -> NormalizedLine:
    pieces: List[str] = []
    kana_pieces: List[str] = []
    changes: List[str] = []
    for surface, text, kana_piece in _spoken(line, particles, numbers):
        if text != surface:
            changes.append(f"{surface}→{text}")
        pieces.append(kana_piece if kana or romaji else text)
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


def spoken_particles(line: str) -> str:
    """かなだけの行は、書かれたとおりに歌う。助詞らしい「は」「へ」があれば「わ」「え」に書き直した行を、無ければ空を返す (知らせるためのもので、歌詞は変えない)。"""
    said = to_kana_line(line) if reader_available() else ""
    if len(said) != len(line):
        return ""
    written = "".join(b if (a, b) in (("は", "わ"), ("へ", "え")) else a for a, b in zip(line, said))
    return "" if written == line else written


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
