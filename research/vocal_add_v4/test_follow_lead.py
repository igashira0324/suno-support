"""follow_lead.py・piano_level.py・harmony.py の確かめ。1 秒で終わる。  server/venv test_follow_lead.py"""
import unittest

import numpy as np

from follow_lead import Grid, agree, as_played, blocks_of, corrected, place, spread, syllables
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
        {"label": "x", "times": [(bar * 16 + u) * UNIT for u in range(bars * 16 + 1)], "transpose": up, "lines": lines,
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
