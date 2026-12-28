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
from lead_melody import already_sung, lead_notes, notices, ticking  # noqa: E402
from lead_placement import CannotPlace, lead_in, map_of, melody, misread, place_lyrics, preview, sheet_pulse  # noqa: E402
from music_key import KeyRegion  # noqa: E402
from song_map import BEATS, FASTEST, Bar, LyricBlock, Placement, SongMap, Tune, finely, place  # noqa: E402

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


def steady(first: int, bars: int, apiece: int, pitches=(69, 67, 65, 64)) -> list:
    """1 小節に apiece 個の、同じ長さの音が続く旋律。"""
    return [((first + k / apiece) * BAR, (first + (k + 1) / apiece) * BAR, pitches[k % len(pitches)]) for k in range(apiece * bars)]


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


class Uneven(unittest.TestCase):
    """行の長さをそろえない置き方と、ゆっくりした旋律 (曲 11、2026-12-27)。"""
    theme = [x for k in (13, 17) for x in phrases(k, 2, notes=7, bars=1) + steady(k + 2, 2, 4)]        # 1・1・2 小節の 3 フレーズを、2 回

    def test_lines_may_have_different_lengths(self) -> None:
        """1 行 1 フレーズで書いた歌詞。前は、3 フレーズを 2 行にまとめて書かないと、1 行 1 小節に詰めていた。"""
        placed, _ = place(flat_song(40), [LyricBlock("Verse 1", ["la"] * 6, [7, 7, 8] * 2)], lead=self.theme)
        self.assertEqual((placed[0].bar, placed[0].bars, placed[0].starts), (13, 8, (0, 16, 32, 64, 80, 96)))
        self.assertEqual([placed[0].line(k, 6) for k in (1, 2, 5)], [(1.0, 1.0), (2.0, 2.0), (6.0, 2.0)])

    def test_equal_lines_are_preferred(self) -> None:
        placed, _ = place(flat_song(40), [LyricBlock("Verse 1", ["la"] * 4, [8, 7, 8, 7])], lead=phrases(13, 4))
        self.assertEqual((placed[0].bar, placed[0].bars_per_line, placed[0].starts), (13, 2, ()))
        self.assertEqual([Placement(0, 4, 16, 2, 2).line(k, 8) for k in (0, 1, 7)], [(0, 2), (2, 2), (14, 2)])

    def test_uneven_lines_begin_only_after_a_long_note_or_a_rest(self) -> None:
        """切れ目の無い 8 分音符の旋律は、行の途中の好きな所で分けない。"""
        placed, _ = place(flat_song(40), [LyricBlock("Verse 1", ["la"] * 3, [16, 16, 32])], lead=steady(12, 8, 8))
        self.assertEqual(placed[0].starts, ())

    def test_only_the_last_line_is_cut_when_the_song_ends(self) -> None:
        """最後の行の途中で曲が終わる。前は、足りない 1〜3 小節のために、最後のサビの行を詰めるか、歌の全部を前へずらすかしていた。"""
        verse, chorus = LyricBlock("Verse 1", ["la"] * 4, [12] * 4), LyricBlock("Chorus", ["la"] * 4, [12] * 4)
        lead = [x for k in range(0, 40, 4) for x in steady(k, 3, 4)]                                  # 4 小節に 12 音のフレーズが、始めから終わりまで続く
        for bars, last in ((42, (12, 4)), (38, (12, 2))):
            song = flat_song(bars)
            for bar in (8, 24):
                song.bars[bar].novelty = 1.0
            placed, _ = place(song, [verse, chorus], lead=[x for x in lead if x[1] <= bars * BAR])
            self.assertEqual([p.bar for p in placed], [8, 24], bars)
            self.assertEqual(([placed[1].line(k, 4) for k in range(3)], placed[1].line(3, 4)), ([(0, 4), (4, 4), (8, 4)], last), bars)

    def test_long_lines_do_not_begin_at_odd_bars(self) -> None:
        """同じくらい合うなら、行の頭が 2 小節の区切りに来る分け方を選ぶ。1 行が 1〜2 小節の短い行は、どの小節から始まってもよい。"""
        tune = Tune(flat_song(40), [x for k in range(8, 24) for x in phrases(k, 1, notes=3, bars=1)])      # 1 小節に 3 音のフレーズが続く
        self.assertEqual(tune.lines(8, 16, [10, 14, 12, 12])[1], (0, 64, 128, 192))                       # 数だけなら、3 小節と 5 小節のほうが近い
        self.assertEqual(tune.lines(8, 6, [3] * 6)[1], (0, 16, 32, 48, 64, 80))

    def test_long_notes_are_sung_slowly(self) -> None:
        """2 分音符ばかりの中間部。遅さの下限が 1 秒 0.9 文字だったころは、1 行を半分の長さに詰めて、離れた所に置いた。"""
        song, lead = at_speed(flat_song(40), phrases(4, 4) + steady(12, 16, 2) + phrases(28, 4), 0.69)
        for bar in (4, 12, 28, 36):
            song.bars[bar].novelty = 0.5
        blocks = [LyricBlock("Verse 1", ["la"] * 4, [8] * 4), LyricBlock("Bridge", ["la"] * 4, [8] * 4), LyricBlock("Chorus", ["la"] * 4, [8] * 4)]
        self.assertEqual([(p.bar, p.bars_per_line, p.times) for p in place(song, blocks, lead=lead)[0]], [(4, 2, 1), (12, 4, 1), (28, 2, 1)])

    def test_a_chorus_is_sung_twice_only_over_a_like_tune(self) -> None:
        """和音は同じまま続いても、旋律が変われば、サビの歌詞をくり返さない (曲 11 は、サビの 2 回目が中間部に乗ってしまった)。"""
        song = flat_song(28)
        song.similarity = np.array([[float((a - b) % 8 == 0) for b in range(28)] for a in range(28)])
        chorus, once = LyricBlock("Chorus", ["la"] * 4, [8] * 4), phrases(4, 4)
        for second, times in ((phrases(12, 4), 2), (steady(12, 8, 2), 1)):
            placed, _ = place(song, [chorus], lead=once + second)
            self.assertEqual((placed[0].bar, placed[0].bars, placed[0].times), (4, 8 * times, times))

    def test_the_preview_looks_at_the_line_where_it_is_sung(self) -> None:
        """行の長さがそろっていなくても、合わない行だけを挙げる。"""
        text = "[Verse 1]\n" + "あかさたなはま\nあかさたなはま\nあかさたなはまら\n" * 2
        shown = preview(text, flat_song(40), phonemes_for, self.theme)["sections"][0]
        self.assertEqual((shown["start"], shown["end"], shown["unfit"]), (26.0, 42.0, []))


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

    def test_letters_are_shown_next_to_the_notes(self) -> None:
        """歌詞の空白で分けた文字の数と、そこで鳴る旋律の、フレーズごとの音の数。歌わない所のフレーズは出ない。"""
        rows = preview(self.text.replace("あかさたなはまら", "あかさた なはまら", 1), flat_song(40), phonemes_for, phrases(13, 6))["sections"][0]["lines"]
        self.assertEqual([(r["morae"], r["phrases"]) for r in rows], [([4, 4], [8]), *[([8], [8])] * 3])

    def test_lines_in_kanji_are_shown_as_they_will_be_sung(self) -> None:
        text = "[Verse 1]\n風の中 一人で歩く\nあかさたなはまら"
        any_kana = lambda kana: ["a"] if len(kana) == 1 else None  # noqa: E731
        rows = preview(text, flat_song(40), any_kana, phrases(13, 4))["sections"][0]["readings"]
        self.assertEqual(rows, [{"line": "風の中 一人で歩く", "kana": "かぜのなか ひとりであるく"}])

    def test_a_space_beside_a_particle_stays_a_break(self) -> None:
        """「あすへ」だけを読むと「へ」のまま、行ごと読むと「え」。読みが違っても、空白の所で分かれる。"""
        any_kana = lambda kana: ["a"] if len(kana) == 1 else None  # noqa: E731
        shown = preview("[Verse 1]\nあすへ 行こうよ\nあかさたなはまら", flat_song(40), any_kana, phrases(13, 4))["sections"][0]
        self.assertEqual((shown["readings"], shown["lines"][0]["morae"]), ([{"line": "あすへ 行こうよ", "kana": "あすえ いこうよ"}], [3, 4]))

    def test_particles_in_a_line_of_kana_are_pointed_out(self) -> None:
        """かなだけの行は、書いたとおりに歌う。助詞の「は」「へ」は、そのままだと「ha」「he」になるので知らせる。語の中の「は」は知らせない。"""
        any_kana = lambda kana: ["a"] if len(kana) == 1 else None  # noqa: E731
        shown = preview("[Verse 1]\nゆきは やまに\nはるかな はな", flat_song(40), any_kana, phrases(13, 4))["sections"][0]
        self.assertEqual((shown["literal"], shown["readings"]), ([{"line": "ゆきは やまに", "better": "ゆきわ やまに"}], []))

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
        self.assertEqual([x["notes"] for part in melody(song, lead)["parts"] for x in part["phrases"]], [14] * 8)
        for song, lead, why in ((None, lead, "4 拍子"), (flat_song(40), None, "主旋律を読めませんでした")):
            with self.assertRaisesRegex(CannotPlace, why):
                melody(song, lead)

    def test_the_melody_falls_into_phrases(self) -> None:
        """半小節の弱起から始まる 7 音、7 音、8 音のフレーズが、4 小節ごとにくり返す (曲 11 の主題)。2 小節ごとの音の数では、分かれ目が見えない。"""
        theme = ((-8, (4, 4, 2, 2, 2, 2, 4)), (14, (2, 2, 2, 2, 2, 4, 4)), (32, (2, 2, 2, 2, 4, 4, 2, 6)))              # (始まり, 長さ)。16 分で数える
        lead = []
        for round_ in range(4):
            for start, lengths in theme:
                at = 64 * round_ + start + 16 * 8
                for k, long in enumerate(lengths):
                    lead.append((at * BAR / 16, (at + long) * BAR / 16, 60 + 2 * k))
                    at += long
        tune = Tune(flat_song(40), lead)
        self.assertEqual([b - a for a, b in lead_placement.phrases(tune)], [7, 7, 8] * 4)
        got = [part["phrases"] for part in melody(flat_song(40), lead)["parts"]]
        self.assertEqual([x["notes"] for part in got for x in part], [7, 7, 8] * 4)
        self.assertEqual(sorted(x["start"] for part in got for x in part)[:4], [15.0, 17.75, 20.0, 23.0])
        gone = [x for x in lead if x[0] != lead[21][0] and x[0] != lead[22][0]]                                   # 2 回目の、フレーズの変わり目の 2 音を読み落としても、ほかの回から分かる
        self.assertEqual([b - a for a, b in lead_placement.phrases(Tune(flat_song(40), gone))], [7, 7, 7, 6, 7, 8] + [7, 7, 8] * 2)
        self.assertEqual(lead_placement.phrases(Tune(flat_song(4), [])), [])

    def test_a_tune_without_breaks_is_cut_at_the_lines(self) -> None:
        """8 分音符がずっと続く旋律は、行の頭になる小節で分ける。"""
        lead = [((16 * 4 + 2 * k) * BAR / 16, (18 + 16 * 4 + 2 * k) * BAR / 16 - BAR, 60 + k % 5) for k in range(64)]
        tune = Tune(flat_song(20), lead)
        self.assertEqual([int(tune.at[a]) for a, _ in lead_placement.phrases(tune, 5.0, range(0, 20, 2))], [64, 96, 128, 160])

    def test_reads_a_transcription(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            lab = Path(folder) / "melody.lab"
            lab.write_text("0.10\t0.50\t67\textra\n0.50\t0.90\t69.0\n\n", encoding="utf-8")
            self.assertEqual(lead_in(lab).heads, ())
            lab.with_name("downbeat.lab").write_text("0.10\t1\n2.10\t2\n\n", encoding="utf-8")
            self.assertEqual([round(t, 3) for t in lead_in(lab).heads], [0.12, 2.12])                       # 同じ採譜が読んだ小節の頭
            self.assertEqual([(round(a, 3), round(b, 3), p) for a, b, p in lead_in(lab)], [(0.12, 0.52, 67), (0.52, 0.92, 69)])      # 採譜は少し早いので、直して読む
            for four, beats in ((4, [(0.12, 1), (0.62, 2)]), (3, [])):                                    # 拍も読む (4 拍子の曲だけ)
                lab.with_name("beat.lab").write_text(f"0.10\t1\t{four}\t4\n0.60\t2\t{four}\t4\n", encoding="utf-8")
                self.assertEqual([(round(t, 3), n) for t, n in lead_in(lab).beats], beats)

    def test_a_melody_sung_by_a_voice_is_read_too(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            lab = Path(folder) / "melody_full.lab"
            lab.write_text("0.0\t1.0\t60\t1\n1.0\t2.0\t72\t0\n1.5\t1.9\t55\t1\n2.0\t3.0\t62\t1\n", encoding="utf-8")
            self.assertEqual([p for *_, p in lead_notes(lab)], [60, 72, 62])                        # 声と重なる楽器の音は、伴奏とみなす
            self.assertEqual(already_sung(lab), "")                                                 # 声が少しだけなら、知らせない
            lab.write_text("0.0\t9.0\t72\t0\n", encoding="utf-8")
            self.assertIn("9 秒", already_sung(lab))

    def test_says_so_if_the_accompaniment_was_read_as_the_melody(self) -> None:
        """長い音の下で、伴奏が同じ高さの短い音を刻む (曲 8)。旋律の音が、短く切れて読まれている。"""
        with tempfile.TemporaryDirectory() as folder:
            lab = Path(folder) / "melody_full.lab"
            lead, ticks = [(1.6 * k, 77 + k % 5) for k in range(40)], [(0.2, 0.2), (0.5, 0.1), (1.0, 0.2), (1.3, 0.1)]
            read = sorted([(at, at + 0.2, pitch) for at, pitch in lead] + [(at + late, at + late + long, 75) for at, _ in lead for late, long in ticks])
            lab.write_text("".join(f"{a:.2f}\t{b:.2f}\t{p}\t1\n" for a, b, p in read), encoding="utf-8")
            self.assertIn("80%", ticking(lab))
            self.assertIn("伴奏の刻み", notices(Path(folder)))
            lab.write_text("".join(f"{at:.2f}\t{at + 1.6:.2f}\t{pitch}\t1\n" for at, pitch in lead), encoding="utf-8")               # 直したあと
            self.assertEqual(ticking(lab), "")
            lab.write_text("".join(f"{0.2 * k:.2f}\t{0.2 * k + 0.2:.2f}\t{77 if k % 16 < 3 else 60 + k % 16}\t1\n" for k in range(160)), encoding="utf-8")   # 旋律に、3 つの連打がある
            self.assertEqual(ticking(lab), "")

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

    def test_the_sheets_beats_are_used_when_the_tempo_changes(self) -> None:
        """伴奏の拍は 1 つのテンポで読む。途中で速さの変わる曲では、採譜の拍に替える。ゆれない曲や、位置がいつも同じだけ違う曲では、替えない。"""
        def heard(times, start=0) -> lead_placement.Heard:
            lead = lead_placement.Heard(phrases(8, 6))
            lead.beats = tuple((float(t), (k + start) % 4 + 1) for k, t in enumerate(times))
            return lead
        steady_beats, song = np.arange(0.0, 79.9, 0.5), flat_song(40)
        faster = np.concatenate([np.arange(0.0, 40.0, 0.5), np.arange(40.0, 79.9, 0.44)])
        for times, why in ((steady_beats, ""), (steady_beats + 0.25, ""), (faster, "テンポ"), (faster[:60], "")):
            self.assertEqual(misread(song, heard(times)), why)
        self.assertEqual(misread(song, phrases(8, 6)), "")                                       # 採譜の拍を読んでいない
        self.assertEqual(misread(song, None), "")
        quick = np.arange(0.0, 79.9, 0.25)                                                       # 採譜は倍の速さ。地図の拍が、2・4 拍目に当たるか、1・3 拍目に当たるか
        self.assertEqual([misread(song, heard(quick, start)) for start in (0, 1)], ["", "裏拍"])
        asked = []

        def look(path, told=(), other_half=False, sheet=()):
            asked.append(len(sheet))
            return song
        with mock.patch.object(lead_placement, "analyze_file", look):
            self.assertEqual((map_of("a.mp3", heard(faster)).told, asked), ("テンポ", [0, 2]))
            self.assertEqual((map_of("a.mp3", heard(steady_beats)).told, asked), ("", [0, 2, 0]))

    def test_a_section_between_two_times_fills_exactly_that_span(self) -> None:
        """歌い終わりも [Interlude @…] の時刻で決まっている区間は、4 小節の倍数でなくても、その長さで歌う。行の長さは、旋律のフレーズに合わせる。
        次の歌の見出しまでの長さは、歌う長さとは限らない (間奏が挟まる曲 5 では、10 小節のうち 8 小節を歌った版が好評)。"""
        def placed(lyrics: str, lead: list) -> list:
            return [(s.at.bar, s.at.bars, [int(16 * s.at.line(k, len(s.block.lines))[0]) for k in range(len(s.block.lines))]) for s in place_lyrics(lyrics, flat_song(40), phonemes_for, lead)]
        long, short, after = "あかさたなはまら\n", "あかさた\n", "\n[Chorus @{}]\n" + 4 * "らまはなたさかあ\n"
        uneven = phrases(4, 1) + phrases(6, 1, 4, 1) + phrases(7, 1) + phrases(9, 1, 4, 1)
        verse = f"[Verse 1 @0:08]\n{long}{short}{long}{short}"
        self.assertEqual(placed(verse + "\n[Interlude @0:20]\n" + after.format("0:24"), uneven + phrases(12, 4)), [(4, 6, [0, 32, 48, 80]), (12, 8, [0, 32, 64, 96])])
        self.assertIn(placed(verse + after.format("0:20"), uneven + phrases(10, 4))[0][1], (4, 8))
        last_is_long = phrases(4, 3) + phrases(10, 1, 8, 3)
        self.assertEqual(placed(f"[Verse 1 @0:08]\n{4 * long}\n[Interlude @0:26]\n" + after.format("0:30"), last_is_long + phrases(15, 4)), [(4, 9, [0, 32, 64, 96]), (15, 8, [0, 32, 64, 96])])
        one = steady(4, 3, 4) + steady(7, 4, 8)                                                                # 1 行だけ。3 小節に 1 文字ずつ
        self.assertEqual(placed("[Verse 1 @0:08]\nあかさたなはまらあかさた\n\n[Interlude @0:14]\n" + after.format("0:24"), one + phrases(12, 4)), [(4, 3, [0]), (12, 8, [0, 32, 64, 96])])

    def test_no_melody_is_lost_around_short_bars(self) -> None:
        """2 拍だけの小節があっても、地図の小節はどれも 4 拍以上。はみ出た所には歌を置けないので、主旋律の鳴っていない所をはみ出させる。"""
        def heads(lengths, *sung_at) -> list:
            counts = [n + 1 for size in lengths for n in range(size)]
            lead = lead_placement.Heard([(1.0 + 0.5 * k, 1.4 + 0.5 * k, 60) for k in sung_at])               # 採譜の拍は 1 秒から。その前に 2 拍ある
            lead.beats = tuple((1.0 + 0.5 * k, n) for k, n in enumerate(counts))
            beats, got = sheet_pulse(lead, 0.5 * (len(counts) + 2))
            np.testing.assert_allclose(beats, 0.5 * np.arange(len(counts) + 3), atol=1e-6)
            return [h - 2 for h in got]
        self.assertEqual(heads([4] * 5), [0, 4, 8, 12, 16, 20])
        self.assertEqual(heads([4, 4, 2, 4, 4], 11), [0, 4, 10, 14, 18])                                      # 2 拍の小節 (8・9 拍目) で旋律が鳴っていなければ、そこをはみ出させる
        self.assertEqual(heads([4, 4, 2, 4, 4], 8, 9), [0, 4, 8, 14, 18])                                     # 鳴っていれば、次の小節の後ろ半分
        self.assertEqual(heads([4, 2, 4, 2, 4, 4], *range(20)), [0, 4, 8, 12, 16, 20])                        # 2 つあるなら、あいだを半小節ずらして、はみ出る所を作らない
        self.assertEqual(heads([4, 3, 4, 4], 0, 8), [0, 7, 11, 15])


if __name__ == "__main__":
    unittest.main()
