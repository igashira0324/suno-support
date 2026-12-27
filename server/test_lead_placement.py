"""Tests for lead_placement.py and the lead-melody part of song_map.place: lyrics go where the instrumental's own melody can carry them.

Run: server/venv/Scripts/python.exe server/test_lead_placement.py   (CPU only, a few seconds)
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from typing import List
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import lead_placement  # noqa: E402
from lead_melody import already_sung, lead_notes, notices  # noqa: E402
from lead_placement import CannotPlace, lead_in, map_of, melody, place_lyrics, preview  # noqa: E402
from music_key import KeyRegion  # noqa: E402
from song_map import BEATS, FASTEST, Bar, LyricBlock, SongMap, Tune, finely, place  # noqa: E402

BAR = 2.0                         # 120 BPM
CONSONANTS = {"あ": [], "か": ["k"], "さ": ["s"], "た": ["t"], "な": ["n"], "は": ["h"], "ま": ["m"], "ら": ["r"]}


def phonemes_for(kana: str):
    return [*CONSONANTS[kana], "a"] if kana in CONSONANTS else None


def flat_song(n: int, confidence: float = 1.0) -> SongMap:
    """どの小節も同じ曲。和音や音量には、歌う場所の手がかりがない。"""
    key = KeyRegion(0.0, n * BAR, 7, "major")
    bars = [Bar(k * BAR, (k + 1) * BAR, ("G", "G"), key, 0.0, 0.0) for k in range(n)]
    return SongMap(n * BAR, 120.0, np.arange(n * BEATS + 1) * BAR / BEATS, np.arange(n + 1) * BEATS, bars, [key], np.eye(n), confidence)


def at_speed(song: SongMap, lead: List[tuple], rate: float) -> tuple:
    """同じ曲を rate 倍の速さで弾いたもの。"""
    bars = [replace(b, start=b.start / rate, end=b.end / rate) for b in song.bars]
    return replace(song, duration=song.duration / rate, tempo=song.tempo * rate, beats=song.beats / rate, bars=bars), [(a / rate, b / rate, p) for a, b, p in lead]


def phrases(first: int, count: int, notes: int = 8, bars: int = 2) -> List[tuple]:
    """first 小節から、bars 小節ごとのフレーズを count 個。8 分音符を並べ、最後の音を次のフレーズの手前まで伸ばす。"""
    out, step = [], BAR / 8
    for k in range(count):
        at = (first + k * bars) * BAR
        out += [(at + i * step, at + (i + 1) * step, 67 + i % 3) for i in range(notes - 1)]
        out.append((at + (notes - 1) * step, at + bars * BAR - step, 67))
    return out


class Tunes(unittest.TestCase):
    def test_how_many_syllables_fit(self) -> None:
        tune = Tune(flat_song(8), phrases(2, 2))
        least, most = tune.room(2, 2)
        self.assertLessEqual(least, 8)
        self.assertGreaterEqual(most, 8)
        self.assertEqual(tune.room(6, 2)[0], 0)                                       # 主旋律の無い所
        right, wrong = tune.cost([8, 8], 2)[[2, 3]]
        self.assertAlmostEqual(right, 0.0)
        self.assertGreater(wrong, 0.2)                                               # フレーズの途中から始まる

    def test_grace_notes_are_part_of_the_note_before(self) -> None:
        plain = [(0.0, 0.5, 67), (0.5, 1.0, 69), (1.0, 2.0, 71)]
        graced = [(0.0, 0.375, 67), (0.375, 0.5, 68), (0.5, 1.0, 69), (1.0, 2.0, 71)]
        song = flat_song(2)
        self.assertEqual(Tune(song, graced).room(0, 1), Tune(song, plain).room(0, 1))

    def test_a_held_note_carries_only_a_few_syllables(self) -> None:
        for seconds, most in ((0.25, 1), (0.5, 2), (1.0, 3), (4.0, 5)):                # 8 分、4 分、2 分、2 小節のばす音
            self.assertLessEqual(Tune(flat_song(8), [(4.0, 4.0 + seconds, 67)]).room(2, 2)[1], most)

    def test_a_fast_song_read_at_half_speed(self) -> None:
        """180 BPM の 8 分音符は、90 BPM と読むと 16 分になる。飾り音とまとめずに、1 音ずつ数える。"""
        song = at_speed(flat_song(8), [], 0.75)[0]                                     # 90 BPM
        run = [(2 * song.time(1) + k * song.time(1) / 16, 2 * song.time(1) + (k + 1) * song.time(1) / 16, 67 + k % 2) for k in range(16)]
        self.assertEqual((finely(song, run), Tune(song, run).room(2, 1)), (2, (12, 16)))
        self.assertEqual(finely(*at_speed(song, run, 1.33)), 1)                        # 120 BPM の 16 分に、1 文字ずつは乗らない
        slow = [(a, a + 2 * (b - a), p) for a, b, p in run[::2]]
        self.assertEqual((finely(song, slow), finely(song, []), finely(song, None)), (1, 1, 1))

    def test_no_melody_at_all(self) -> None:
        self.assertEqual(Tune(flat_song(4), []).room(0, 2), (0, 0))


class Places(unittest.TestCase):
    verse = LyricBlock("Verse 1", ["la"] * 4, [8] * 4)

    def test_lyrics_go_to_the_phrases_of_the_melody(self) -> None:
        song = flat_song(40)
        for first in (6, 13, 25):
            placed, _ = place(song, [self.verse], lead=phrases(first, 4))
            self.assertEqual((placed[0].bar, placed[0].bars_per_line), (first, 2))

    def test_without_the_melody_nothing_changes(self) -> None:
        song, blocks = flat_song(40), [self.verse, LyricBlock("Chorus", ["la"] * 4, [9] * 4)]
        self.assertEqual(place(song, blocks), place(song, blocks, lead=None))

    def early_band(self) -> tuple:
        """伴奏の区切りが、旋律より 2 小節早い曲 (地図, 主旋律, 歌詞)。どのセクションも 3 行ぶん動いて、最後の 2 小節は 1 つの音をのばす。"""
        song, lead = flat_song(52), []
        for first, notes, edge, early in ((12, (16, 16, 16, 1), 0.25, 1.0), (20, (8, 8, 8, 1), 0.23, 0.8), (28, (16, 16, 8, 1), 0.21, 0.25), (36, (16, 16, 8, 1), 0.24, 0.85)):
            song.bars[first].novelty, song.bars[first - 2].novelty = edge, early
            lead += [((first + 2 * k + 2 * i / n) * BAR, (first + 2 * k + 2 * (i + 1) / n) * BAR, 67) for k, n in enumerate(notes) for i in range(n)]
        chorus = LyricBlock("Chorus", ["la"] * 4, [17, 15, 13, 4])
        return song, lead, [LyricBlock("Verse 1", ["la"] * 4, [16, 13, 14, 5]), LyricBlock("Pre-Chorus", ["la"] * 4, [10, 9, 11, 3]), chorus, chorus]

    def test_the_melody_decides_when_the_band_changes_earlier(self) -> None:
        """5 分の練習曲で、全部 2 小節早く置いた。のばした音にいくらでも文字が乗る数え方では、1 行目がそこに乗ってしまう。"""
        song, lead, blocks = self.early_band()
        self.assertEqual([(p.bar, p.bars_per_line) for p in place(song, blocks, lead=lead)[0]], [(12, 2), (20, 2), (28, 2), (36, 2)])

    def test_the_speed_of_the_song_does_not_move_the_lyrics(self) -> None:
        """同じ曲を遅く弾いても速く弾いても、同じ小節で歌う。0.6 倍では Pre-Chorus を 1 行 1 小節に詰め、1.6 倍では断っていた (2026-12-25)。
        本物の速い曲では、前奏を埋めようとして、A メロの 1 行を倍に伸ばしもした。"""
        song, lead, blocks = self.early_band()
        for rate in (0.5, 0.6, 0.8, 1.2, 1.4, 1.6):
            other, tune = at_speed(song, lead, rate)
            self.assertEqual([(p.bar, p.bars_per_line) for p in place(other, blocks, lead=tune)[0]], [(12, 2), (20, 2), (28, 2), (36, 2)], rate)

    def test_a_verse_runs_into_its_chorus(self) -> None:
        """前奏でもサビと同じ数の音が鳴る曲。A メロを前奏に置いて長い間をあけるより、サビのすぐ前に置く。"""
        blocks = [self.verse, LyricBlock("Pre-Chorus", ["la"] * 4, [8] * 4), LyricBlock("Chorus", ["la"] * 4, [12] * 4)]
        placed, _ = place(flat_song(44), blocks, lead=phrases(2, 4) + phrases(12, 8) + phrases(28, 4, notes=12))
        self.assertEqual([p.bar for p in placed], [12, 20, 28])


class Lyrics(unittest.TestCase):
    text = "[Intro]\n[Verse 1]\nあかさたなはまら\nあかさたなはまら\nあかさたなはまら\nあかさたなはまら"

    def test_the_preview_is_where_it_will_be_sung(self) -> None:
        song, lead = flat_song(40), phrases(13, 4)
        sung = place_lyrics(self.text, song, phonemes_for, lead)
        self.assertEqual([(s.at.bar, s.block.morae, len(s.lines[0])) for s in sung], [(13, [8] * 4, 8)])
        shown = preview(self.text, song, phonemes_for, lead)
        self.assertEqual((shown["tuned"], shown["placement"]), (True, "map"))
        self.assertEqual([(b["label"], b["row"], b["start"], b["end"], b["timed"], b["unfit"]) for b in shown["sections"]], [("Verse 1", 1, 26.0, 42.0, False, [])])
        self.assertFalse(preview(self.text, song, phonemes_for)["tuned"])

    def test_lines_in_kanji_are_shown_as_they_will_be_sung(self) -> None:
        text = "[Verse 1]\n風の中 一人で歩く\nあかさたなはまら"
        any_kana = lambda kana: ["a"] if len(kana) == 1 else None  # noqa: E731
        rows = preview(text, flat_song(40), any_kana, phrases(13, 4))["sections"][0]["readings"]
        self.assertEqual(rows, [{"line": "風の中 一人で歩く", "kana": "かぜのなか ひとりであるく"}])

    def test_a_given_time_is_kept(self) -> None:
        shown = preview(self.text.replace("[Verse 1]", "[Verse 1 @0:40]"), flat_song(40), phonemes_for, phrases(13, 4))["sections"][0]
        self.assertEqual((shown["start"], shown["timed"]), (40.0, True))

    def test_lines_that_do_not_fit_are_named(self) -> None:
        crowded = "[Verse 1 @0:26]\nあかさたなはまら\nあかさたなはまらあかさたなはまらあか\nあかさたなはまら\nあか"
        rows = preview(crowded, flat_song(40), phonemes_for, phrases(13, 4))["sections"][0]["unfit"]
        self.assertEqual([(r["morae"], r["morae"] > r["most"]) for r in rows], [(18, True), (2, False)])

    def test_says_why_it_cannot_be_sung(self) -> None:
        for lyrics, song, why in ((self.text, None, "4 拍子"), (self.text, replace(flat_song(40), strong=0.0), "4 拍子"), ("[Intro]", flat_song(40), "歌詞がありません"),
                                  (self.text, flat_song(2), "収まりません")):
            with self.assertRaisesRegex(CannotPlace, why):
                place_lyrics(lyrics, song, phonemes_for)

    def test_says_what_to_shorten(self) -> None:
        line, half = "あかさたなはまら", FASTEST * BAR                                      # 1 小節で歌える文字の数
        song = flat_song(10)
        with self.assertRaisesRegex(CannotPlace, "16 小節いりますが、曲は 10 小節.*14 文字より長い行.*16 文字"):
            place_lyrics("[Verse 1]\n" + f"{line * 2}\n" * 8, song, phonemes_for, phrases(2, 4))
        self.assertEqual(int(half), 14)
        with self.assertRaisesRegex(CannotPlace, "11 小節いりますが、曲は 10 小節です。行を減らしてください$"):
            place_lyrics("[Verse 1]\n" + f"{line}\n" * 11, song, phonemes_for, phrases(2, 4))
        with self.assertRaisesRegex(CannotPlace, "64 文字.*2 行に分けて"):
            place_lyrics("[Verse 1]\n" + line * 8, flat_song(40), phonemes_for, phrases(2, 4))

    def test_a_very_short_line_can_be_sung(self) -> None:
        self.assertEqual(len(place_lyrics("[Outro]\nあ\nあ", flat_song(12), phonemes_for, phrases(2, 4, notes=1))), 1)

    def test_how_many_letters_to_write(self) -> None:
        """歌詞を書く前に見る数。1 行の長さは、曲の速さと音の多さで決まる。"""
        song, lead = flat_song(40), phrases(12, 8, notes=14)
        for rate, notes, bars, seconds in ((0.6, 14, 2, 6.7), (1.0, 14, 2, 4.0), (1.5, 14, 2, 2.7), (1.5, 7, 4, 5.3)):
            got = melody(*at_speed(song, phrases(12, 8, notes=notes), rate))
            self.assertEqual((got["bars"], got["seconds"]), (bars, seconds), (rate, notes))
        rows = [line for part in melody(song, lead)["parts"] for line in part["lines"]]
        self.assertEqual([(r["start"], r["notes"]) for r in rows if r["notes"]], [(24.0 + 4 * k, 14) for k in range(8)])
        self.assertTrue(all(r["most"] >= r["notes"] for r in rows))
        for song, lead, why in ((None, lead, "4 拍子"), (flat_song(40), None, "主旋律を読めませんでした")):
            with self.assertRaisesRegex(CannotPlace, why):
                melody(song, lead)

    def test_reads_a_transcription(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            lab = Path(folder) / "melody.lab"
            lab.write_text("0.10\t0.50\t67\textra\n0.50\t0.90\t69.0\n\n", encoding="utf-8")
            self.assertEqual(lead_in(lab).heads, ())
            lab.with_name("downbeat.lab").write_text("0.10\t1\n2.10\t2\n\n", encoding="utf-8")
            self.assertEqual([round(t, 3) for t in lead_in(lab).heads], [0.12, 2.12])                       # 同じ採譜が読んだ小節の頭
            self.assertEqual([(round(a, 3), round(b, 3), p) for a, b, p in lead_in(lab)], [(0.12, 0.52, 67), (0.52, 0.92, 69)])      # 採譜は少し早いので、直して読む

    def test_a_melody_sung_by_a_voice_is_read_too(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            lab = Path(folder) / "melody_full.lab"
            lab.write_text("0.0\t1.0\t60\t1\n1.0\t2.0\t72\t0\n1.5\t1.9\t55\t1\n2.0\t3.0\t62\t1\n", encoding="utf-8")
            self.assertEqual([p for *_, p in lead_notes(lab)], [60, 72, 62])                        # 声と重なる楽器の音は、伴奏とみなす
            self.assertEqual(already_sung(lab), "")                                                 # 声が少しだけなら、知らせない
            lab.write_text("0.0\t9.0\t72\t0\n", encoding="utf-8")
            self.assertIn("9 秒", already_sung(lab))

    def test_says_so_if_the_song_is_not_in_four(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            sheet = Path(folder)
            (sheet / "beat.lab").write_text("0.1\t1\t6\t8\n0.4\t2\t6\t8\n", encoding="utf-8")
            self.assertEqual(notices(sheet), "")                                                                   # まだ採譜の途中
            (sheet / "melody_full.lab").write_text("0.0\t1.0\t60\t1\n", encoding="utf-8")
            self.assertIn("6/8 拍子", notices(sheet))
            (sheet / "beat.lab").write_text("0.1\t1\t4\t4\n0.6\t2\t4\t4\n", encoding="utf-8")
            self.assertEqual(notices(sheet), "")

    def test_the_transcription_is_asked_only_when_the_bar_line_is_unclear(self) -> None:
        """伴奏だけで小節の頭がはっきり分かる曲では、採譜の小節の頭を見ない。"""
        lead = lead_placement.Heard(phrases(8, 6))
        lead.heads = (0.5, 2.5)
        for confidence, asked in ((1.0, [()]), (0.9, [(), (0.5, 2.5)])):
            with mock.patch.object(lead_placement, "analyze_file", side_effect=lambda path, told=(): flat_song(40, confidence)) as look:
                self.assertEqual(map_of("a.mp3", lead).confidence, confidence)
            self.assertEqual([call.kwargs.get("told", ()) for call in look.call_args_list], asked)

    def test_the_melody_tells_which_half_of_the_bar_comes_first(self) -> None:
        """伴奏だけでは、どちらが 1 拍目かを決めきれない曲。フレーズの頭とのばした音が来るほうを、1 拍目にする。"""
        def songs(confidence, strong=1.0):
            return lambda path, other_half=False: replace(flat_song(40, confidence), strong=strong, tempo=99.0 if other_half else 120.0)
        for late in (0.0, BAR / 2):
            lead = [(a + late, b + late, p) for a, b, p in phrases(8, 6)]
            for confidence, strong, turned in ((0.0, 1.0, late > 0), (1.0, 1.0, False), (0.0, 0.0, False)):         # はっきりした曲と、4 拍子でない曲では、変えない
                with mock.patch.object(lead_placement, "analyze_file", songs(confidence, strong)):
                    self.assertEqual((map_of("a.mp3", lead).tempo == 99.0, map_of("a.mp3").tempo), (turned, 120.0), (late, confidence, strong))
        self.assertEqual(len(place_lyrics("[Verse 1]\nあかさた\n", flat_song(40, 0.0), phonemes_for)), 1)                 # 1・3 拍目が分かれば、断らない


if __name__ == "__main__":
    unittest.main()
