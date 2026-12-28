"""歌詞の読み (lyrics_ja.py) のテスト。

    server/venv/Scripts/python.exe -X utf8 server/test_lyrics_ja.py
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lyrics_ja import process_line  # noqa: E402


class Readings(unittest.TestCase):
    def same(self, words: str) -> None:
        """words = 「漢字=読み」を空白でつないだもの。助詞の「を・は・へ」は、発音どおり「お・わ・え」。"""
        for pair in words.split():
            text, want = pair.split("=")
            with self.subTest(text):
                self.assertEqual(process_line(text).kana, want)

    def test_words_the_dictionary_reads_in_another_way(self) -> None:
        self.same("一人で歩く=ひとりであるく 二人の夜=ふたりのよる 誰一人=だれひとり 側にいて=そばにいて 雲の間を=くものあいだお 角を曲がる=かどおまがる 他に何も=ほかになにも "
                  "一歩ずつ=いっぽずつ 三日三晩=みっかみばん 体中が=からだじゅうが 虹色の=にじいろの 罪と罰=つみとばつ 何の為に=なんのために 嵐の後=あらしのあと 瞬く間に=またたくまに "
                  "彷徨って=さまよって 引き千切る=ひきちぎる 癒やされる=いやされる 失くさないで=なくさないで 神々の=かみがみの 目と目が=めとめが")

    def test_words_of_many_songs(self) -> None:
        """歌詞によく出る言葉 1,400 (test_readings.txt)。USUAL に足したときに、ほかの言葉の読みを変えていないかを見る。「/」の右は、それでもよい読み。"""
        words = (Path(__file__).parent / "test_readings.txt").read_text(encoding="utf-8").split()
        self.assertGreater(len(words), 1300)
        wrong = [(word, found) for word, found in ((w, process_line(w.split("=")[0]).kana) for w in words) if found not in word.split("=")[1].split("/")]
        self.assertEqual(wrong, [])

    def test_words_side_by_side(self) -> None:
        """同じ 1 文字の名詞が、並びで別の読みになる所 (「強い君」のくん、「今夢を」のこん、「いつか風が」のふう)。"""
        self.same("強い君が=つよいきみが 明日君に=あしたきみに 今夜君と=こんやきみと 未来君に=みらいきみに 田中君が=たなかくんが 翔太君と=しょうたくんと "
                  "今君に=いまきみに 今夢を=いまゆめお 今心に=いまこころに 今夜も=こんやも 今世紀=こんせいき 今大会=こんたいかい "
                  "いつか風が=いつかかぜが いつか人は=いつかひとわ ひとり道を=ひとりみちお 外国人が=がいこくじんが 無人島で=むじんとうで 宇宙船が=うちゅうせんが "
                  "遥かな海=はるかなうみ 遙かな海=はるかなうみ いつか愛で=いつかあいで 愛でるように=めでるように 遠い都へ=とおいみやこえ 東京都に=とうきょうとに "
                  "ずっと側で=ずっとそばで こちら側=こちらがわ 夏空に=なつぞらに 目と耳=めとみみ")

    def test_only_where_the_words_are_separate(self) -> None:
        self.same("十一人=じゅういちにん 一人前=いちにんまえ 二人三脚=ににんさんきゃく 向こう側=むこうがわ 召喚術=しょうかんじゅつ 三日後=みっかご 三度に=さんどに 土曜日=どようび "
                  "他人=たにん 時間=じかん 四角い=しかくい 特色=とくしょく 十三日=じゅうさんにち")

    def test_numbers(self) -> None:
        """モデルに渡す文では、漢字は残し、算用数字だけをかなにする。"""
        found = process_line("2人で行く、11人と一人は")
        self.assertEqual((found.text, found.kana), ("ふたりで行く、じゅういち人と一人わ", "ふたりでいく、じゅういちにんとひとりわ"))
        self.assertEqual(process_line("2人", numbers=False).text, "2人")


if __name__ == "__main__":
    unittest.main()
