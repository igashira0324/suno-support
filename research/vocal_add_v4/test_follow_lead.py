"""follow_lead.py・piano_level.py・harmony.py の確かめ。1 秒で終わる。  server/venv test_follow_lead.py"""
import sys
import unittest
from typing import Optional
from unittest import mock

import numpy as np

import follow_lead
from follow_lead import EASY, RULES, SAFE, V3, Grid, agree, answers, as_played, blocks_of, breaths, bridged, clock, corrected, folded, gentle, graced, inhaled, landing, level_out, matched, place, registers, ring, rounds, same_keys, same_songs, settle, spread, stays, syllables, winded
from harmony import second_voice
from piano_level import HIGH, LOW, Sound

UNIT = 60 / 120 / 4                                       # 120 BPM の 16 分 = 0.125 秒


def line(text: str, ends: str) -> dict:
    """ends の | の前が文節の終わり。例: line("さかなをやいた", "さかなを|やいた|")"""
    marks, k = [], 0
    for c in ends:
        if c == "|":
            marks[k - 1] = True
        else:
            marks.append(False)
            k += 1
    return {"text": text, "ends": marks, "morae": [{"kana": c, "phonemes": ["cl"] if c == "っ" else ["k", "a"]} for c in text]}


def plan(sections: list) -> dict:
    """sections = [(始まりの小節, 小節数, 移調, [行])]。1 行は 2 小節。"""
    return {"tempo": 120, "sections": [
        {"label": "x", "bar": bar, "times": [(bar * 16 + u) * UNIT for u in range(bars * 16 + 1)], "transpose": up, "lines": lines,
         "groups": [{"line": i, "bar": 2 * i} for i in range(len(lines))]} for bar, bars, up, lines in sections]}


def melody(pitches: list, first_bar: int = 0, length: int = 4) -> list:
    return [((first_bar * 16 + i * length) * UNIT, (first_bar * 16 + (i + 1) * length) * UNIT, p) for i, p in enumerate(pitches)]


class Played:
    """piano_level.Sound の代わり。本当に弾いている音だけが強い。"""

    def __init__(self, notes: list, grid: Grid):
        self.on = {(u, p) for a, b, p in notes for u in range(grid.index(a), grid.index(b))}
        self.start = {(grid.index(a), p) for a, _, p in notes}

    def look(self, u: int, p: int) -> tuple:
        return (15.0 if (u, p) in self.start else 0.0), (0.0 if (u, p) in self.on else -20.0)


TUNE = [79, 79, 81, 83, 81, 79, 78, 76]                   # 4 分音符 8 つ = 2 小節


class FollowLead(unittest.TestCase):
    def test_every_note_is_the_lead(self):
        lines = [line("あかいとりがとんだ", "あかい|とりが|とんだ|"), line("しろいねこがあるく", "しろい|ねこが|あるく|")]
        p = plan([(0, 4, 0, lines)])
        grid = Grid(p)
        notes = spread(melody(TUNE * 2), grid)
        block = blocks_of(p, grid)[0]
        pitch, head = agree([block], notes, Played(melody(TUNE * 2), grid))
        units = syllables(block["lines"])
        _, got = place(units, pitch, head, block["planned"], 0, 64)
        self.assertEqual(len(got), 18)
        self.assertTrue(all(b > a for a, b in got))
        self.assertTrue(all(x[1] <= y[0] for x, y in zip(got, got[1:])))
        self.assertGreater(got[9][0], got[8][1])           # 行のあいだに息継ぎ
        self.assertTrue(all(a % 2 == 0 for a, _ in got))   # 8 分より細かく刻まない

    def test_a_fast_song_keeps_its_eighth_notes(self):
        """倍の速さとみる曲。半分の速さの目盛りでは 8 分音符が 1 つおきに消える。小節を 2 つに分けても、歌う時刻は変わらない。"""
        sys.path.append(str(V3.parent))
        from compose_song import finer
        p = plan([(2, 4, 0, [line("あかいとり", "あかい|とり|")] * 2)])
        for s in p["sections"]:
            s.update(bar=2, bars=4, per=2, chords=[["Em", "C"]] * 4, groups=[{"line": i, "bar": 2 * i, "bars": 2} for i in range(2)])
        fine = finer(p)
        slow, fast = Grid(p), Grid(fine)
        self.assertEqual((fine["tempo"], fine["sections"][0]["per"], fine["sections"][0]["bars"], fine["sections"][0]["chords"][:2]), (240, 4, 8, [["Em", "Em"], ["C", "C"]]))
        self.assertTrue(all(abs(slow.when(u) - fast.when(2 * u)) < 1e-3 for u in range(-16, 80)))
        run = melody(TUNE, 2, length=1)
        self.assertEqual((len(spread(run, slow)), len(spread(run, fast))), (4, 8))
        self.assertEqual([b["planned"] for b in blocks_of(fine, fast)], [[2 * u for u in b["planned"]] for b in blocks_of(p, slow)])

    def test_repeats_share_the_words_and_fix_misreadings(self):
        lines = [line("さかなをやいた", "さかなを|やいた|"), line("たまごがならぶよ", "たまごが|ならぶよ|")]
        p = plan([(0, 8, 0, lines * 2), (8, 4, 1, lines)])
        p["sections"][0]["groups"] = [{"line": i, "bar": 2 * i} for i in range(4)]
        wrong = TUNE[:]
        wrong[2] = 86                                      # 1 回目だけ、採譜が 1 音まちがえた
        lead = melody(wrong + TUNE + TUNE * 2) + melody([q + 1 for q in TUNE * 2], 8)
        real = melody(TUNE * 4) + melody([q + 1 for q in TUNE * 2], 8)
        grid = Grid(p)
        notes = spread(lead, grid)
        sound = Played(real, grid)
        members = blocks_of(p, grid)
        self.assertEqual([m["at"] for m in members], [0, 64, 128])
        one, strike = agree(members, notes, sound)
        self.assertEqual([one[u] for u in range(0, 32, 4)], TUNE)
        for m in members:
            self.assertEqual([as_played(m, one, strike, notes, sound)[u] for u in range(0, 32, 4)], TUNE)

    def test_a_repeat_with_another_tune_keeps_its_own(self):
        """同じ歌詞でも、旋律を変えて弾いている回は、まとめない。少しの読み違いやオクターブのちがいなら、まとめる。"""
        lines = [line("あかいとりがとんだ", "あかい|とりが|とんだ|")]
        p = plan([(0, 2, 0, lines), (2, 2, 0, lines), (4, 2, 0, lines), (6, 2, 2, lines)])
        nearly, other = [91, 91, 93, 95, 93, 91, 90, 90], [72, 74, 76, 74, 72, 71, 69, 67]
        grid = Grid(p)
        notes = spread([n for i, tune in enumerate((TUNE, nearly, other, [q + 2 for q in TUNE])) for n in melody(tune, 2 * i)], grid)
        blocks = blocks_of(p, grid)
        self.assertEqual([[blocks.index(b) for b in g] for g in same_songs(blocks, notes)], [[0, 1, 3], [2]])

    def test_how_much_of_the_score_is_the_lead(self):
        """主旋律と同じ高さ (オクターブ違いも) の時間を、区間ごとに数える。休みの中と、違う高さは、合っていない。"""
        grid = Grid(plan([(0, 1, 0, []), (1, 1, 0, [])]))
        note = lambda u, v, p, kana="あ": {"start": grid.when(u) + 0.03, "end": grid.when(v) + 0.03, "pitch": p, "kana": kana}  # noqa: E731
        lead = [[grid.when(u) + 0.03, grid.when(v) + 0.03, p] for u, v, p in ((0, 8, 72), (8, 16, 74), (16, 24, 76))]
        parts = [("A", 0.0, [note(0, 7, 60), note(7, 8, 60, "っ"), note(8, 16, 62)]), ("B", 2.04, [note(16, 20, 64), note(20, 24, 65), note(24, 32, 64)])]
        self.assertEqual(matched(parts, lead, grid, 0.03), {"all": round(19 / 31, 3), "parts": [["A", 0.0, 1.0], ["B", 2.0, 0.25]]})

    def test_a_chorus_sung_twice_in_a_row_is_counted_twice(self):
        """続けて 2 回歌うサビは、1 つの区間に入っている。どちらの回の話かが分かるように、時刻つきで分ける。"""
        p = plan([(0, 4, 0, [line("あかい", "あかい|")] * 2), (4, 2, 0, [line("さかな", "さかな|")])])
        p["sections"][0]["groups"] = [{"line": i, "bar": 2 * i} for i in range(2)]
        got, bar = rounds(p), 16 * Grid(p).unit
        self.assertEqual([round((start - p["sections"][0]["times"][0]) / bar, 2) for _, start, _ in got], [0, 2, 4])
        self.assertEqual([round((end - start) / bar, 2) for _, start, end in got], [2, 2, 2])
        self.assertEqual((clock(0.4), clock(69.98), clock(600)), ("0:00", "1:09", "10:00"))

    def test_a_long_rest_is_sung_through_only_to_avoid_a_rush(self):
        """主旋律が 1 小節鳴って 1 小節休む所に、文字の多い行を置く。16 分に詰め込まずに、休みの中でも歌う。文字の少ない行は、休みに入らない。"""
        one = {u: 72 + u // 4 for u in range(16)} | {u: 72 for u in range(32, 48)}
        strike = {0, 4, 8, 12, 32, 36, 40, 44}
        for words, ends, through in (("さかなをやいたあさにみた", "さかなを|やいた|あさに|みた|", True), ("さかなをやいた", "さかなを|やいた|", False)):
            _, got, rest = settle(syllables([line(words, ends)]), one, strike, [0], 0, 30, 32, False, False, RULES["words"])
            self.assertEqual((rest > 4, any(u >= 18 for u, _ in got)), (through, through), words)
            self.assertGreaterEqual(min(v - u for u, v in got), 2, words)

    @staticmethod
    def quick_theme(times: int) -> tuple:
        """曲 4 のサビの形。2 小節に 11 音で、頭と、フレーズのあいだは 8 分休符だけ。返すのは (11 文字の行の並び, 16 分ごとの高さ, 音の頭)"""
        one, starts = {}, []
        for at in range(2, 32 * times, 32):
            for n, q in ((2, 77), (4, 80), (2, 79), (4, 82), (2, 80), (4, 84), (2, 82), (4, 85), (2, 84), (2, 80), (2, 77)):
                starts.append(at)
                one.update({u: q for u in range(at, at + n)})
                at += n
        return syllables([line("さかなをあしたのあさに", "さかなを|あしたの|あさに|")] * times), one, starts

    def test_a_section_does_not_cut_into_the_phrase_before(self):
        """曲 4 の終わり。休みなく駆け上がる前奏のあと、2 小節ずつ上る旋律が続く。息継ぎの休みを足すと、1 行目を 14 個 (1 小節近く) 前の、前奏の途中へ押し出していた。"""
        one, starts = {}, []
        run, climb = ((2, 72), (4, 75), (4, 75), (4, 78)), ((6, 53), (6, 55), (6, 56), (6, 58), (4, 60), (4, 63))
        at = -14
        for n, q in (*run, *climb, *((n, q + 12) for n, q in climb), *((n, q + 24) for n, q in climb[:4]), (8, 84)):
            starts.append(at)
            one.update({u: q for u in range(at, at + n)})
            at += n
        rows = [line("さかなをやくあさのうみ", "さかなをやく|あさのうみ|")] * 2 + [line("さかなやくあさのみ", "さかなやく|あさのみ|")]
        first = lambda busy: settle(syllables(rows), one, set(starts), [0, 32, 64], -16, 96, 96, False, True, RULES["words"], (3, {2}), busy)[1][0][0]  # noqa: E731
        self.assertEqual(first(set()), -14)                                               # 前が休みなら、長い弱起から入ってよい
        self.assertGreaterEqual(first(set(range(-17, 0))), -4)                            # 前のフレーズが鳴っているなら、割り込まない

    def test_a_phrase_begins_after_a_rest_on_the_downbeat(self):
        """頭を 8 分休む 2 小節のフレーズを、くり返す旋律。休みをつないで数えると、前のフレーズの終わりの音から歌い始め、終わりの 3 音を歌わなくなる (曲 4 のサビ)。"""
        units, one, starts = self.quick_theme(3)
        _, got, _ = settle(units, one, set(starts), [0, 32, 64], 0, 96, 96, False, False, RULES["words"])
        self.assertEqual([u for u, _ in got], starts)

    def test_a_fast_song_breathes_every_other_line(self):
        """8 分休符が 0.17 秒しかない速い曲 (曲 4 のサビは、21 秒のあいだ息を継げなかった)。1 行ごとに長く休むと旋律が崩れるので、6 秒までに 1 度だけ、しっかり休む。"""
        self.assertEqual(breaths([0, 32, 64, 96], 128, 0.084), (3, {2}))
        self.assertEqual(breaths([0, 64, 128], 192, 0.084), (3, {1, 2}))                  # 1 行が 5.4 秒なら、毎行
        self.assertEqual(breaths([0, 32, 64, 96], 128, 0.117), (2, set()))                # 128 BPM までの曲は、8 分休符で足りる
        units, one, starts = self.quick_theme(4)
        for breath, long in (((2, set()), []), ((3, {2}), [2])):
            _, got, _ = settle(units, one, set(starts), [0, 32, 64, 96], 0, 128, 128, False, False, RULES["words"], breath)
            rests = {s["line"]: b[0] - a[1] for s, a, b in zip(units[1:], got, got[1:]) if s["first"]}
            self.assertEqual([k for k, n in rests.items() if n > 2], long)
            self.assertEqual([u for s, (u, _) in zip(units, got) if s["line"] == 0], starts[:11])        # 休みを延ばさない行は、1 音に 1 文字のまま

    def test_what_is_played_this_time_wins(self):
        lines = [line("さかなをやいた", "さかなを|やいた|")]
        p = plan([(0, 4, 0, lines * 2)])
        p["sections"][0]["groups"] = [{"line": i, "bar": 2 * i} for i in range(2)]
        other = TUNE[:]
        other[3] = 84                                      # 2 回目は、本当に違う音を弾いている
        lead = melody(TUNE + other)
        grid = Grid(p)
        notes = spread(lead, grid)
        sound = Played(lead, grid)
        members = blocks_of(p, grid)
        one, strike = agree(members, notes, sound)
        self.assertEqual(as_played(members[1], one, strike, notes, sound)[12], 84)
        self.assertEqual(as_played(members[0], one, strike, notes, sound)[12], 83)

    def test_a_note_ringing_in_the_band_is_not_taken_for_the_tune(self):
        """2 回目だけ違う音を弾き、その高さが 1 回目の伴奏にも響いている。弾き始めていなければ、1 回目は 1 回目の音で歌う。"""
        lines = [line("さかなをやいた", "さかなを|やいた|")]
        p = plan([(0, 4, 0, lines * 2)])
        p["sections"][0]["groups"] = [{"line": i, "bar": 2 * i} for i in range(2)]
        other = TUNE[:]
        other[3] = 90
        lead, grid = melody(TUNE + other), Grid(p)
        notes, members = spread(lead, grid), blocks_of(p, grid)

        def tunes(ringing: tuple) -> list:
            sound = Played(lead, grid)
            plain = sound.look
            sound.look = lambda u, q: ringing if (u, q) == (12, 90) else plain(u, q)
            one, strike = agree(members, notes, sound)
            self.assertEqual(one[12], 90)
            return [as_played(m, one, strike, notes, sound)[12] for m in members]
        self.assertEqual(tunes((0.0, -6.0)), [83, 90])
        self.assertEqual(tunes((12.0, -6.0)), [90, 90])                       # 1 回目にも弾き始めているなら、そろえた高さのまま

    def test_a_misreading_shared_by_most_repeats_is_fixed(self):
        """4 回のうち 3 回の採譜が同じようにまちがえていても、実際の音に合う読みを選ぶ。"""
        lines = [line("さかなをやいた", "さかなを|やいた|")]
        p = plan([(0, 4, 0, lines * 2), (4, 4, 1, lines * 2)])
        for sec in p["sections"]:
            sec["groups"] = [{"line": i, "bar": 2 * i} for i in range(2)]
        wrong = TUNE[:]
        wrong[4] = 79
        up = lambda tune: [q + 1 for q in tune]  # noqa: E731
        grid = Grid(p)
        notes = spread(melody(wrong + wrong) + melody(up(wrong + TUNE), 4), grid)
        sound = Played(melody(TUNE * 2) + melody(up(TUNE * 2), 4), grid)
        members = blocks_of(p, grid)
        one, strike = agree(members, notes, sound)
        self.assertEqual([one[u] for u in range(0, 32, 4)], TUNE)
        for m in members:
            self.assertEqual([as_played(m, one, strike, notes, sound)[u] for u in range(0, 32, 4)], TUNE)

    def put(self, lines: list, notes: list) -> tuple:
        """notes = [(長さ (16 分の数), 高さ), …] に、行を割り当てる。返すのは (文字, 割り当て, 音の頭)。"""
        p = plan([(0, 2 * len(lines), 0, lines)])
        grid, lead, at = Grid(p), [], 0
        for n, q in notes:
            lead.append((at * UNIT, (at + n) * UNIT, q))
            at += n
        block = blocks_of(p, grid)[0]
        pitch, head = agree([block], spread(lead, grid), Played(lead, grid))
        units = syllables(block["lines"])
        return units, place(units, pitch, head, block["planned"], 0, block["size"])[1], head

    def test_a_new_word_starts_where_a_note_starts(self):
        """言葉の頭は、のばしている音の途中にも、フレーズが落ち着く長い音にも置かない (「あさが|き…た」が「あさがきー|た」に聞こえる)。"""
        units, got, head = self.put([line("あさがきた", "あさが|きた|")], [(2, 79), (2, 76), (6, 83), (2, 79), (2, 83), (2, 79), (16, 79)])
        self.assertTrue(units[3]["word"])
        self.assertIn(got[3][0], head)
        self.assertNotEqual(got[3][0], 16)                                    # 16 から先が、落ち着く長い音
        self.assertEqual(got[4][0], 16)

    def test_the_same_vowel_is_separated(self):
        """「しろい いぬ」の い と い は、つなげると 1 つの長い「い」に聞こえる。高さを変えるか、短い間を置く。"""
        row = line("しろいいぬが", "しろい|いぬが|")
        for k in (2, 3):
            row["morae"][k]["phonemes"] = ["i"]
        units, got, _ = self.put([row], [(2, 79), (2, 79), (2, 79), (2, 79), (2, 81), (6, 79), (16, 78)])
        self.assertTrue(units[3]["same"])
        flat = [79] * 8 + [81] * 2 + [79] * 6 + [78] * 16
        self.assertTrue(got[3][0] > got[2][1] or flat[got[3][0]] != flat[got[3][0] - 1], got)

    def test_a_space_in_the_words_leaves_a_breath(self):
        """歌詞の空白では、前の文字をのばすか、息を入れる。"""
        notes = [(2, 79), (2, 81), (4, 81), (2, 83), (2, 81), (4, 78), (16, 76)]
        for pauses in ([], [4]):
            _, got, _ = self.put([{**line("さかながおよぐ", "さかなが|およぐ|"), "pauses": pauses}], notes)
            self.assertEqual(got[3][1] - got[3][0] >= 4 or got[4][0] > got[3][1], bool(pauses), got)

    def test_doubled_consonant_joins_the_mora_before(self):
        units = syllables([line("まっち", "まっち|")])
        self.assertEqual([(u["kana"], bool(u["stop"])) for u in units], [("ま", True), ("ち", False)])

    def test_ornaments_are_folded(self):
        p = plan([(0, 1, 0, [line("あ", "あ|")])])
        notes = spread([(0, 6 * UNIT, 79), (6 * UNIT, 7 * UNIT, 81), (7 * UNIT, 8 * UNIT, 79), (8 * UNIT, 16 * UNIT, 78)], Grid(p))
        self.assertEqual(notes, [(0, 6, 79), (6, 8, 81), (8, 16, 78)])

    def test_a_note_heard_by_some_but_not_played_is_dropped(self):
        """一部の回の採譜だけが「打ち直した」と読んだ音は、実際に弾いていなければ、前の音をのばす。逆に、本当に弾いた音は 1 回だけの読みでも採る。"""
        lines = [line("さかなをやいた", "さかなを|やいた|")]
        p = plan([(0, 4, 0, lines * 2)])
        p["sections"][0]["groups"] = [{"line": i, "bar": 2 * i} for i in range(2)]
        bar = 16 * UNIT
        real = [(0, bar / 2, 81), (bar / 2, bar, 79), (bar, 2 * bar, 78)]                       # ラ (2 分) ソ (2 分) ファ♯ (全)
        first = [(0, bar / 4, 81), (bar / 4, bar / 2, 79), (bar / 2, bar, 79), (bar, 2 * bar, 78)]   # 1 回目は、ありもしないソを足した
        second = [(0, bar, 81), (bar, 2 * bar, 78)]                                            # 2 回目は、本当のソを聞き落とした
        later = lambda notes: [(a + 2 * bar, b + 2 * bar, q) for a, b, q in notes]  # noqa: E731
        grid = Grid(p)
        one, strike = agree(blocks_of(p, grid), spread(first + later(second), grid), Played(real + later(real), grid))
        self.assertEqual([one[u] for u in range(0, 32, 4)], [81, 81, 79, 79, 78, 78, 78, 78])
        self.assertEqual(sorted(u for u in strike if 0 <= u < 32), [0, 8, 16])

    def pickup(self, third_plays: bool) -> list:
        """3 回の繰り返し。直前の弱起は、2 回ともシ。3 回目の採譜はファと読んでいる。返すのは、回ごとの弱起の高さ。"""
        p = plan([(bar, 2, 0, [line("さかなをやいた", "さかなを|やいた|")]) for bar in (1, 5, 9)])
        grid = Grid(p)
        before = lambda bar, q: ((bar * 16 - 4) * UNIT, bar * 16 * UNIT, q)  # noqa: E731
        tunes = [n for bar in (1, 5, 9) for n in melody(TUNE, bar)]
        lead = sorted(tunes + [before(1, 83), before(5, 83), before(9, 77)])
        real = tunes + [before(1, 83), before(5, 83)] + ([before(9, 77)] if third_plays else [])
        notes, sound, members = spread(lead, grid), Played(real, grid), blocks_of(p, grid)
        one, strike = agree(members, notes, sound)
        return [as_played(m, one, strike, notes, sound)[-4] for m in members]

    def test_a_pickup_during_a_break_follows_the_other_repeats(self):
        self.assertEqual(self.pickup(third_plays=False), [83, 83, 83])

    def test_a_pickup_really_played_differently_is_followed(self):
        self.assertEqual(self.pickup(third_plays=True), [83, 83, 77])

    def test_the_corrected_melody_changes_only_the_misreading(self):
        p = plan([(0, 2, 0, [line("さかなをやいた", "さかなを|やいた|")])])
        grid = Grid(p)
        at = lambda rows: [(u * UNIT, v * UNIT, q) for u, v, q in rows]  # noqa: E731
        raw = at([(0, 6, 79), (6, 7, 81), (7, 8, 79), (8, 12, 86), (12, 16, 83), (16, 24, 81), (24, 32, 81)])       # 86 は読み違い。24 では打ち直していない
        block = blocks_of(p, grid)[0]
        block["pitch"] = {**{u: 79 for u in range(6)}, 6: 81, 7: 81, **{u: 78 for u in range(8, 12)}, **{u: 83 for u in range(12, 16)}, **{u: 81 for u in range(16, 32)}}
        block["strike"] = {0, 6, 8, 12, 16}
        got = [(round(a / UNIT), round(b / UNIT), q) for a, b, q in corrected(raw, [block], grid, 0.0)]
        self.assertEqual(got, [(0, 6, 79), (6, 7, 81), (7, 8, 79), (8, 12, 78), (12, 16, 83), (16, 32, 81)])


    def test_a_repeat_played_an_octave_higher_is_sung_like_the_others(self):
        """最後のサビだけ 1 オクターブ上で弾く曲で、音ごとにオクターブが入れ替わらない。"""
        lines = [line("さかなをやいた", "さかなを|やいた|")]
        p = plan([(0, 2, 0, lines), (2, 2, 0, lines), (4, 2, 0, lines)])
        lead = melody(TUNE) + melody(TUNE, 2) + melody([q + 12 for q in TUNE], 4)
        grid = Grid(p)
        notes, members, sound = spread(lead, grid), blocks_of(p, grid), Played(lead, grid)
        level_out(members, notes)
        self.assertEqual([m["lift"] for m in members], [0, 0, 12])
        one, strike = agree(members, notes, sound)
        self.assertEqual([one[u] for u in range(0, 32, 4)], TUNE)
        for m in members:
            self.assertEqual([as_played(m, one, strike, notes, sound)[u] for u in range(0, 32, 4)], TUNE)

    @staticmethod
    def note(length: float, line: int, pitch: int, inside: Optional[int] = None) -> tuple:
        """registers に渡す 1 音。inside = 文字の途中の音なら、跳躍をならした高さ。"""
        return length, line, [pitch if inside is None else inside], inside is None

    def test_one_octave_for_the_whole_song_when_it_fits(self):
        low, high = EASY
        rows = [[self.note(0.5, 0, low + 12), self.note(0.5, 0, high + 12)], [self.note(0.5, 1, low + 14)]]
        self.assertEqual(registers(rows), [[-12, -12], [-12]])

    def test_the_octave_never_changes_inside_a_line(self):
        """広い音域の旋律でも、移し方を替えるのは行の変わり目だけ。1 音だけ低くはみ出したくらいでは、替えない。"""
        calm, deep = [64, 66, 67, 64, 66, 67], [45, 47, 48, 45, 47, 48]
        rows = [[self.note(0.5, 0, q) for q in calm] + [self.note(0.5, 1, q) for q in deep]]
        way = registers(rows)[0]
        self.assertEqual((set(way[:6]), set(way[6:])), ({0}, {12}))
        self.assertTrue(all(SAFE[0] <= q + s <= SAFE[1] for q, s in zip(calm + deep, way)))
        one_low = [[self.note(0.2, 0, q) for q in calm[:3] + [54] + calm[3:]]]
        self.assertEqual(set(registers(one_low)[0]), {0})

    def test_the_last_word_lands_on_the_last_note(self):
        """小節の線をまたぐ最後の 1 音 (ソ → ド → レ のレ) が、区間の外へ切れていても、歌はそこで終わる (曲 10 のサビの終わり)。"""
        tune = {10: 67, 11: 67, 12: 72, 13: 72, **dict.fromkeys(range(14, 18), 74)}
        rest = {**tune, 18: 62, 19: 62, 20: 65}                                               # 1 オクターブ下から、間奏の音型が始まる
        for v in (13, 14):                                                                    # 息継ぎのために、ド の途中で終えた所からも
            self.assertEqual([[landing(v, x, 72).get(k, 72) for k in range(12, 24)] for x in (tune, rest)], [[72, 72] + [74] * 10] * 2)
        for other in ({**tune, 18: 76, 19: 76}, {**tune, 20: 76}, {k: p for k, p in tune.items() if k < 16}):      # なめらかに続くなら、楽器のフレーズの始まり。一瞬だけの音へも行かない
            self.assertEqual(landing(14, other, 72), {})
        self.assertEqual((landing(14, tune, 67), landing(20, tune, 72)), ({}, {}))            # 跳ぶ所と、主旋律がもう休んでいる所

    def test_a_flourish_at_the_end_does_not_lower_the_line(self):
        """行の最後の文字をのばすあいだに、楽器が 1 オクターブ上へ駆け上がっても、行は元の高さで歌う (曲 10 のサビの手前)。"""
        last = folded([[0, 6, 75], [6, 12, 85]], 0, 127)
        self.assertEqual(last, [75, 73])
        line = [self.note(0.19 if k % 2 else 0.4, 0, q) for k, q in enumerate([71, 66, 73, 68, 74, 70])] + [self.note(0.58, 0, 75), self.note(0.58, 0, 85, last[1])]
        self.assertEqual(set(registers([line])[0]), {0})

    def test_fast_notes_do_not_flip_between_octaves(self):
        """速い連打を、採譜が 1 オクターブ行き来して読んでも、歌は同じ高さで続ける (曲 4)。遅い曲の跳躍、速い 6 度の跳躍、1 文字の中の跳躍 (gentle が直す) では、移し方を替えない。"""
        def sung(length: float, pitches: list, inside={}) -> list:  # noqa: B006
            return [q + s for q, s in zip(pitches, registers([[self.note(length, 0, q, inside.get(k)) for k, q in enumerate(pitches)]])[0])]
        self.assertEqual(sung(0.17, [65, 77, 77, 65, 77, 77, 65, 77, 65, 67, 68, 70, 68, 67]), [65] * 9 + [67, 68, 70, 68, 67])
        for length, tune in ((0.33, [65, 77, 65, 67, 68]), (0.17, [60, 68, 60, 64, 65])):
            self.assertEqual(sung(length, tune), tune)
        self.assertEqual(sung(0.16, [64, 64, 76, 64, 66], {2: 64}), [64, 64, 76, 64, 66])
        mixed = [65, 65, 67, 65, 70, 72, 61, 75, 61, 63, 63, 65, 67]                          # くり返しの 2 回を 1 オクターブちがえて読み、混ざった行
        self.assertEqual(sung(0.17, mixed), [65, 65, 67, 65, 70, 72, 73, 75, 73, 75, 75, 77, 79])

    def test_two_octaves_at_once_are_worse_than_one(self):
        """3 オクターブを駆け上がる旋律。低い所から順に歌い、いちばん上だけを下げる。高い行のすぐあとに、2 オクターブ下から始めない (曲 4)。"""
        rise = [7, 8, 10, 12, 15, 17]
        rows = [[self.note(0.5, line, 48 + 12 * line + q) for line in range(3) for q in rise[:6 - 2 * (line == 2)]]]
        self.assertEqual(registers(rows)[0], [0] * 12 + [-12] * 4)

    def test_the_voice_does_not_leap_inside_a_syllable(self):
        """1 文字を歌うあいだにインストが 1 オクターブ跳んでも、歌は跳ばない。"""
        self.assertEqual(gentle([[0, 1, 64], [1, 2, 76]]), [[0, 2, 64]])                         # ミ4 → ミ5。同じ高さでのばす
        self.assertEqual(gentle([[0, 1, 57], [1, 3, 69]]), [[0, 3, 69]])                         # 長いほうの高さにそろえる
        self.assertEqual(gentle([[0, 1, 69], [1, 2, 59]]), [[0, 1, 69], [1, 2, 71]])             # ラ4 → シ3 は、隣のシ4 へ
        for easy in ([[0, 1, 64], [1, 2, 59], [2, 3, 62]], [[0, 4, 67]], [[0, 2, 60], [2, 4, 67]]):
            self.assertEqual(gentle(easy), easy)                                                 # 5 度までの動きは、そのまま
        self.assertEqual(gentle([[0, 2, 77], [2, 3, 68]]), [[0, 2, 77], [2, 3, 68]])             # 出せない高さ (ラ♭5) へは移さない

    def test_short_rests_do_not_break_the_words(self):
        self.assertEqual(bridged({0: 79, 1: 79, 4: 81, 16: 83}, 4), {0: 79, 1: 79, 2: 79, 3: 79, 4: 81, 16: 83})

    def test_the_loose_rule_ignores_where_words_begin(self):
        """3・4 番の置き方。言葉の頭を特別に扱わず、拍のとおりに置く。"""
        row = [line("あさがきた", "あさが|きた|")]
        self.assertTrue(any(u["word"] for u in syllables(row)))
        self.assertFalse(any(u["word"] or u["pause"] or u["same"] for u in syllables(row, RULES["loose"].words)))


class Flow(unittest.TestCase):
    """歌をつなげる置き方 (--rule flow)。"""
    FAST = 0.075                                                              # 200 BPM の 16 分 (秒)

    def sing(self, rule: str, times: int = 3) -> tuple:
        """のびやかな旋律。2 小節に 6 音で、休みがない。行は 6 文字。返すのは (文字, 割り当て, 音の頭)"""
        one, starts, at = {}, [], 0
        for _ in range(times):
            for n, q in ((6, 72), (6, 74), (4, 76), (6, 77), (6, 76), (4, 74)):
                starts.append(at)
                one.update({u: q for u in range(at, at + n)})
                at += n
        units, planned = syllables([line("さかなのあさ", "さかなの|あさ|")] * times), [32 * k for k in range(times)]
        breath = breaths(planned, 32 * times, self.FAST, RULES[rule].flow)
        return units, settle(units, one, set(starts), planned, 0, 32 * times, 32 * times, False, False, RULES[rule], breath, unit=self.FAST)[1], starts

    def test_a_fast_song_with_long_notes_is_not_rushed(self):
        """200 BPM の付点 8 分は 0.45 秒。16 分の数で数えると、のばしすぎに見えて、言葉を詰めて歌い終え、残りの旋律のあいだ黙っていた (曲 5 のサビ)。"""
        rests, kept = {}, {}
        for rule in ("words", "flow"):
            units, got, starts = self.sing(rule)
            kept[rule] = sum(u in starts for u, _ in got) / len(got)                            # 主旋律の音の頭で歌い始める文字
            rests[rule] = [b[0] - a[1] for s, a, b in zip(units[1:], got, got[1:]) if s["first"]]
        self.assertGreater(max(rests["words"]), 4)
        self.assertLessEqual(max(rests["flow"]), 3)
        self.assertGreater(kept["flow"], max(0.8, kept["words"]))

    def test_a_breath_is_still_taken(self):
        units, got, _ = self.sing("flow", 4)
        self.assertEqual(breaths([0, 32, 64, 96], 128, self.FAST, True), (3, {2}))
        self.assertGreaterEqual(next(b[0] - a[1] for s, a, b in zip(units[1:], got, got[1:]) if s["first"] and s["line"] == 2), 3)
        self.assertEqual(breaths([0, 64, 128], 192, 0.104, True), (3, {1, 2}))                      # 1 行が 6 秒を超えるなら、0.3 秒
        self.assertEqual(breaths([0, 32, 64, 96], 128, 0.125, True), (2, {1, 2, 3}))             # ゆっくりした曲でも、続けて歌うのは 6 秒まで

    SLOWLY = 60 / 83 / 4                                                      # 83 BPM の 16 分 (秒)

    def slowly(self, words: str, ends: str, notes: tuple, begin: int, size: int) -> tuple:
        """ゆっくりした旋律 (曲 11 の形) に、1 行を置く。notes = [(長さ, 高さ), …] を begin から並べる。返すのは (音の頭, 文字の始まり)"""
        one, starts, at = {}, [], begin
        for n, q in notes:
            starts.append(at)
            one.update({u: q for u in range(at, at + n)})
            at += n
        got = settle(syllables([line(words, ends)]), one, set(starts), [0], -16, size, size, False, False, RULES["flow"], breaths([0], size, self.SLOWLY, True),
                     {u for u in one if u < 0}, self.SLOWLY)[1]
        return starts, [u for u, _ in got]

    def test_long_notes_of_a_slow_tune_take_one_syllable_each(self):
        """ふつうの音が 0.72 秒の中間部に、音と同じ数の文字。決まった秒数で長さを数えると、最初の長い音を飛ばし、別の長い音を 2 つに割っていた。"""
        starts, sung = self.slowly("あおいうみべのいえ", "あおい|うみべの|いえ|", ((8, 81), (4, 79), (4, 77), (8, 76), (4, 77), (4, 79), (12, 76), (4, 72), (12, 69)), 0, 64)
        self.assertEqual(sung, starts)

    def test_a_half_bar_pickup_after_a_long_note_is_sung(self):
        """7 音の主題が、半小節の弱起から始まる。前のフレーズが長い音で落ち着いていれば、そこから 7 文字。前がまだ動いているなら、割り込まない。"""
        theme = ((4, 74), (4, 76), (2, 77), (2, 76), (2, 72), (2, 69), (4, 74))
        starts, sung = self.slowly("くだもののはこ", "くだものの|はこ|", ((8, 72), *theme), -16, 16)
        self.assertEqual(sung, starts[1:])
        starts, sung = self.slowly("くだもののはこ", "くだものの|はこ|", ((2, 72), (2, 74), (2, 76), (2, 77), *theme), -16, 16)
        self.assertGreaterEqual(sung[0], -4)

    def test_two_lines_of_a_slow_tune_part_at_the_planned_bar(self):
        """17 音に 17 文字の 2 行。次の行が予定の小節の頭から入るなら、その手前の (落ち着かない) 音で行を終え、息を継いで、1 音 1 文字のまま進む (曲 11 の中間部)。"""
        notes = ((8, 76), (4, 77), (4, 79), (8, 81), (4, 79), (4, 77), (4, 76), (4, 74), (4, 76), (4, 77), (8, 81), (4, 79), (4, 77), (4, 76), (4, 74), (4, 73), (4, 74), (16, 76))
        one, starts, at = {}, [], 0
        for n, q in notes:
            starts.append(at)
            one.update({u: q for u in range(at, at + n)})
            at += n
        units = syllables([line("さかなをやくのあさ", "さかなを|やくの|あさ|"), line("うみのひかりだ", "うみの|ひかりだ|")], True)
        self.assertEqual(len(units), 16)
        got = settle(units, one, set(starts), [0, 48], 0, at, at, False, False, RULES["flow"], breaths([0, 48], at, self.SLOWLY, True), unit=self.SLOWLY)[1]
        begins = [u for u, _ in got]
        self.assertEqual(begins[9], 48)                                                              # 2 行目は、予定の小節の頭から
        self.assertGreaterEqual((begins[9] - got[8][1]) * self.SLOWLY, 0.2)                            # その前で息を継ぐ
        self.assertTrue(set(begins) <= set(starts), begins)                                          # どの音も割らない

    def test_a_long_line_breathes_at_the_space(self):
        """1 行で 11 秒 (曲 11 の中間部)。空白があれば、そこで 0.3 秒より長く息を継ぐ。空白が無くても、息の続かない長さなら、長い音のあとの言葉の切れ目で継ぐ。"""
        notes = ((8, 81), (4, 79), (4, 77), (8, 76), (4, 77), (4, 79), (12, 81), (4, 79), (4, 77), (4, 76), (4, 77), (4, 79))
        for words, plain, added in (("さかなをやくの あさのうみで", [6], [6]), ("さかなをやくのあさのうみで", [], [3])):      # 足す前と、足したあと。6 = 「の」のあと、3 = 「を」のあと
            unit = line(words.replace(" ", ""), "さかなを|やくの|あさの|うみで|")
            unit["pauses"] = [words.index(" ")] if " " in words else []
            one, starts, at = {}, [], 0
            for n, q in notes:
                starts.append(at)
                one.update({u: q for u in range(at, at + n)})
                at += n
            put = lambda us: settle(us, one, set(starts), [0], 0, 64, 64, False, False, RULES["flow"], breaths([0], 64, self.SLOWLY, True), unit=self.SLOWLY)  # noqa: E731, B023
            rests = lambda got: [k for k, (a, b) in enumerate(zip(got, got[1:])) if (b[0] - a[1]) * self.SLOWLY > 0.3]  # noqa: E731
            units = syllables([unit], True)
            self.assertEqual(rests(put(units)[1]), plain, words)
            _, (_, got, _) = inhaled(units, put, self.SLOWLY)
            self.assertEqual(rests(got), added, words)
            self.assertIsNone(winded(units, got, self.SLOWLY))
            self.assertIsNone(winded(units, put(units)[1], self.FAST))                              # 速い曲なら、同じ形の行に息継ぎは要らない

    DANCE = 60 / 128 / 4                                                      # 128 BPM の 16 分 (秒)

    def dance(self, notes: tuple, new: bool = True, words: str = "さかなは|あさ|みる|", pause: int = 4) -> list:
        """ダンス曲の旋律に、空白で分けた 2 つの言葉の行を置く。返すのは文字の始まり。new = 前打音と、遅れた入り、早い入りの決まりを使うか"""
        one, starts, at = {}, [], 0
        for n, q in notes:
            starts.append(at)
            one.update({u: q for u in range(at, at + n)})
            at += n
        row = {**line(words.replace("|", ""), words), "pauses": [pause]}
        with mock.patch.object(follow_lead, "LATE", follow_lead.LATE if new else 0.0), mock.patch.object(follow_lead, "AHEAD", follow_lead.AHEAD if new else 0.12):
            got = settle(syllables([row], True), one, graced(one, set(starts), self.DANCE) if new else set(starts), [0], 0, at, at, False, False, RULES["flow"], breaths([0], at, self.DANCE, True), unit=self.DANCE)[1]
        return [a for a, _ in got]

    def test_the_second_word_does_not_come_in_late(self):
        """サビの節回しが、拍の上の短い音から、弱い 16 分の長い音へすべる (曲 15)。短い音に 1 文字は乗らないので、そこで息を継いで、2 つ目の言葉を 16 分 1 つ遅れて始めていた。
        どの行もそうなので、音程は合っているのに、「なんかずれている」「音痴に聞こえる」と言われた。"""
        tune = ((2, 72), (2, 74), (2, 76), (2, 74), (4, 72), (1, 74), (3, 76), (4, 74), (4, 72), (8, 71))
        self.assertEqual(self.dance(tune, new=False), [0, 2, 4, 6, 13, 16, 20, 24])
        self.assertEqual(self.dance(tune), [0, 2, 4, 6, 12, 16, 20, 24])

    def test_no_word_moves_on_before_the_tune_does(self):
        """同じ高さの付点 8 分が 2 つ続く節回し (曲 17)。2 つ目の文字を、8 分の位置に均して、楽器より 16 分 1 つ早く歌っていた。ほとんどの行にあったので、リズムが合っていないように聞こえる。"""
        tune = ((2, 68), (2, 67), (2, 67), (2, 63), (2, 63), (3, 60), (3, 60), (2, 58), (2, 68), (2, 68), (2, 68), (2, 68), (3, 63), (3, 65))
        heads = [sum(n for n, _ in tune[:k]) for k in range(len(tune))]
        words = {"words": "みあげたそらの|あおさだけが|", "pause": 6}
        self.assertEqual(set(self.dance(tune, new=False, **words)) - set(heads), {28})                # 次の音 (29) の 16 分前
        self.assertEqual(self.dance(tune, **words), heads[:13])

    def test_a_grace_note_is_one_note_with_the_next(self):
        one = {**dict.fromkeys(range(0, 10), 72), 10: 74, **dict.fromkeys(range(11, 16), 76)}
        self.assertEqual(graced(one, {0, 10, 11}, self.DANCE), {0, 10})
        self.assertEqual(graced(one, {0, 10, 11}, 0.18), {0, 10, 11})                                # ゆっくりした曲の 16 分には、1 文字が乗る
        self.assertEqual(graced(one, {0, 10, 11, 12}, self.DANCE), {0, 10, 11, 12})                  # 16 分が続く、速い節回し
        self.assertEqual(graced({**one, **dict.fromkeys(range(11, 16), 81)}, {0, 10, 11}, self.DANCE), {0, 10, 11})      # 遠くへ跳ぶのは、すべりではない
        self.assertEqual(graced(one, {0, 9, 10}, self.DANCE), {0, 9, 10})                            # 弱い 16 分から拍へ入る、ふつうの弱起

    def test_the_last_syllable_waits_through_a_pickup(self):
        """行の終わりぎわに一瞬だけ動く音へは、ついていかない。長く動くなら、ついていく。"""
        tune = {**dict.fromkeys(range(0, 6), 72), **dict.fromkeys(range(6, 12), 74)}
        self.assertEqual([stays(0, v, tune, self.FAST) for v in (6, 8, 9)], [6, 6, 9])
        self.assertEqual(stays(0, 7, tune, 0.25), 7)

    def test_the_last_syllable_does_not_follow_a_fill(self):
        """行の終わりの長い文字の途中で、主旋律の楽器が遠くへ跳んで合いの手を始めたら、歌は前の高さのままのばす。5 度までの動きには、ついていく。"""
        tune = lambda *steps: {4 * i + k: p for i, p in enumerate(steps) for k in range(4)}  # noqa: E731
        self.assertEqual([answers(0, 12, tune(*steps)) for steps in ((74, 57, 60), (74, 72, 57), (74, 67, 69), (74, 74, 74))], [4, 8, 12, 12])
        self.assertEqual(answers(5, 12, tune(74, 57, 60)), 12)

    def test_the_end_of_a_verse_rings(self):
        """しばらく歌が無い所の前では、主旋律が同じ高さを打ち直すあいだ、のばし続ける。違う音へ進むなら、短すぎない所まで。次の歌の前には息を残す。"""
        same, moves = dict.fromkeys(range(0, 60), 69), {**dict.fromkeys(range(0, 6), 69), **dict.fromkeys(range(6, 60), 72)}
        self.assertEqual(ring(0, 6, same, 60, self.FAST), 29)
        self.assertEqual(ring(0, 6, moves, 60, self.FAST), 16)
        self.assertEqual(ring(0, 6, same, 10, self.FAST), 10)
        self.assertEqual(ring(0, 6, same, 4, self.FAST), 6)

    def test_the_same_tune_read_in_another_key_is_one_tune(self):
        """和音から読んだ調だけが違って、鳴っている旋律は同じサビ。"""
        rows = [line("さかなをやいた", "さかなを|やいた|")]
        p = plan([(0, 2, 0, rows), (2, 2, 5, rows), (4, 2, 5, rows)])
        grid, tune = Grid(p), [72, 74, 76, 77, 79, 77, 76, 74]
        notes = spread(melody(tune) + melody(tune, 2) + melody([q + 1 + k % 3 for k, q in enumerate(tune)], 4), grid)
        blocks = blocks_of(p, grid)
        self.assertEqual(len(same_songs(blocks, notes)), 3)
        same_keys(blocks, notes)
        self.assertEqual([b["transpose"] for b in blocks], [0, 0, 5])
        self.assertEqual([len(g) for g in same_songs(blocks, notes)], [2, 1])


class Silence(unittest.TestCase):
    def test_nothing_counts_as_played_while_the_piano_rests(self):
        level = np.full((5, HIGH - LOW), -45.0)
        level[:, 83 - LOW] = -30.0
        level[3] = -85.0                                   # 4 つ目の 16 分は、ほとんど無音。残り響きの中でいちばん強い音でも、弾いてはいない
        level[3, 83 - LOW] = -72.0
        rise = np.zeros_like(level)
        rise[:, 83 - LOW] = 12.0
        sound = Sound(level, rise, first=-1)
        self.assertEqual(sound.look(0, 83), (12.0, 0.0))
        self.assertEqual(sound.look(0, 80), (0.0, -15.0))
        self.assertEqual(sound.look(2, 83), (-30.0, -30.0))
        self.assertEqual(sound.look(99, 83), (-30.0, -30.0))


class Harmony(unittest.TestCase):
    """ト長調 (family = 7) の下ハモ。伴奏で鳴っている音名だけを渡す。"""

    def under(self, tune: list, playing: set, side: str = "low", other: dict = {}) -> list:
        class Band:
            def look(self, note: dict, pitch: int) -> tuple:
                there = pitch % 12 in playing
                return float(there), float(not there and bool({(pitch + 1) % 12, (pitch - 1) % 12} & playing))
        notes = [{"start": .5 * i, "end": .5 * i + .5, "pitch": q} for i, q in enumerate(tune)]
        return second_voice(notes, {"transpose": 0}, 7, side, Band(), {(None, k): p for k, p in other.items()})

    def test_thirds_when_the_band_plays_them(self):
        self.assertEqual(self.under([71, 69, 67], {7, 11, 9, 5, 4, 6}), [67, 66, 64])          # シ ラ ソ → ソ ファ♯ ミ

    def test_never_a_note_that_rubs(self):
        """ラの 3 度下のファ♯は、伴奏のソと半音で当たる。鳴っているレ (5 度下) か、ミ (4 度下) にする。"""
        self.assertIn(self.under([69], {7, 11, 2, 9})[0] % 12, (2, 4))
        self.assertEqual(self.under([69], {7, 11, 4, 9}), [64])

    def test_the_upper_voice_listens_to_the_lower_one(self):
        """主旋律がレ、下ハモが 4 度下のラのとき、上ハモを 4 度上のソにすると、ラと短 7 度で濁る。ラを知っていれば、そのオクターブ上のラにする
        (3 度上のファ♯は、伴奏のソと半音で当たる)。伴奏にソが無ければ、ファ♯にする。"""
        self.assertEqual(self.under([74], {7, 2, 9}, "high"), [79])
        self.assertEqual(self.under([74], {7, 2, 9}, "high", {0.0: 69}), [81])
        self.assertEqual(self.under([74], {6, 2, 9}, "high", {0.0: 69}), [78])


if __name__ == "__main__":
    unittest.main()
