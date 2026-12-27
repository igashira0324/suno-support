"""band_song.py・band_pick.py・band_join.py・band_check.py (新しい伴奏) の確かめ。CPU だけ、10 秒ほど。  server/venv test_band.py"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

import band_check
import band_join
import band_pick
import band_song

band_song.ready_paths()
import flash_song  # noqa: E402
import map_check  # noqa: E402
import song_map  # noqa: E402
from follow_lead import Grid  # noqa: E402
from lead_placement import EARLY  # noqa: E402
from music_key import KeyRegion  # noqa: E402
from song_map import Bar, SongMap  # noqa: E402

SR = band_join.SR


def write(path: Path, what) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(what if isinstance(what, str) else json.dumps(what, ensure_ascii=False), encoding="utf-8")


class Names(unittest.TestCase):
    def test_a_number_means_another_performance(self):
        self.assertEqual([band_song.split_band(x) for x in ("rock", "rock2", "rock9", "rock1", "rock10", "jazz", "", "Rock")], [("rock", 1), ("rock", 2), ("rock", 9), None, None, None, None, None])
        takes = [name for band in ("rock", "rock2", "drive") for more in (False, True) for name in band_song.takes_of("lead_flow", band, more)]
        self.assertEqual(len(set(takes)), len(takes))                                     # 作り足したものも、別の演奏とは重ならない
        homes = {band_song.home(score, band) for score in ("lead_flow", "lead_words") for band in ("rock", "rock2", "drive")}
        self.assertEqual((len(homes), homes & set(takes)), (6, set()))
        self.assertEqual(band_song.title_of("rock2"), band_song.BANDS["rock"].name + "（別の演奏 2）")

    def test_the_original_can_be_added_to_the_same_performance(self):
        """_own (元の演奏も重ねる) は、同じ演奏に、元の演奏を足すだけ。演奏し直さない。"""
        own = "rock2" + band_song.OWN
        self.assertEqual((band_song.split_band(own), band_song.home("lead_flow", own)), (("rock", 2), band_song.home("lead_flow", "rock2")))
        self.assertEqual(band_song.title_of(own), band_song.title_of("rock2") + " + 元の演奏")
        self.assertIsNone(band_song.split_band("jazz" + band_song.OWN))

    def test_every_band_can_play_every_section(self):
        for key, band in band_song.BANDS.items():
            self.assertEqual(set(band.tags), set(band_song.TITLE), key)
            self.assertTrue(band.name and band.about and band.brief and all(band.tags.values()), key)
            self.assertIn("singing in Japanese", band.caption)                            # 歌ごと作らせる (伴奏が歌に場所を譲る)
            self.assertNotRegex(band.caption + " ".join(sum(band.tags.values(), [])), r"(?i)instrumental|no vocals|hatsune|suno")


class Score(unittest.TestCase):
    """120 BPM の小さな曲: 前奏 2 小節、Verse 4 小節、短いつなぎ 2 小節、Chorus 4 小節、後奏 3 小節。"""
    UNIT = 60 / 120 / 4

    @staticmethod
    def song(beats: np.ndarray, chords: list) -> SongMap:
        """曲の地図。拍の時刻と、小節ごとの和音 (前半, 後半)。"""
        key = KeyRegion(0.0, float(beats[-1]), 9, "major")
        bars = [Bar(float(beats[4 * k]), float(beats[4 * k + 4]), pair, key, 0.0, 0.0) for k, pair in enumerate(chords)]
        return SongMap(float(beats[-1]), 60 / float(np.median(np.diff(beats))), beats, np.arange(len(chords) + 1) * 4, bars, [key], np.eye(len(chords)), 1.0)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.map = self.song(0.5 * np.arange(57), [("A", "A")] * 14)
        for what, name, value in ((band_song, "HERE", base / "v4"), (band_song, "V3", base / "v3"), (map_check, "cached_map", lambda *_, **__: self.map)):
            patcher = mock.patch.object(what, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        section = lambda label, kind, bar, bars, first: {"label": label, "kind": kind, "bar": bar, "bars": bars, "transpose": 0, "chords": [["A", "A"]] * bars, "lines": [{"text": f"{label} の行"}],  # noqa: E731
                                                        "start": bar * 16 * self.UNIT, "end": (bar + bars) * 16 * self.UNIT, "times": [(bar * 16 + u) * self.UNIT for u in range(bars * 16 + 1)], "first": first}
        self.plan = {"tempo": 120.0, "key": "A", "key_name": "A major", "instrumental": "a.mp3", "sections": [section("Verse 1", "verse", 2, 4, 0), section("Chorus", "chorus", 8, 4, 100)]}
        write(base / "v3" / "cs_t" / "plan.json", self.plan)
        notes = lambda s: [{"start": (s["bar"] * 16 + 4 * k) * self.UNIT, "end": (s["bar"] * 16 + 4 * k + 4) * self.UNIT, "pitch": 69 + k % 5, "kana": "っ" if k == 5 else "あ", "line": s["first"]}  # noqa: E731
                           for k in range(4 * s["bars"] - 2)]
        write(base / "v3" / "fs_t" / "lead_flow" / "score.json", {"sections": [{"section": k, "notes": notes(s)} for k, s in enumerate(self.plan["sections"], 1)]})
        lead = base / "v4" / "work" / "t" / "_lead"
        write(lead / "song.json", {"late": 0.0})
        write(lead / "sheetsage" / "melody_full.lab", "".join(f"{k * 0.5:.3f}\t{k * 0.5 + 0.5:.3f}\t{69 + k % 5}\t0\n" for k in range(56)))        # 14 小節、休みなし
        write(lead / "sheetsage" / "chord.lab", "0.0\t28.0\tBb:min7/b3\n")
        write(lead / "sheetsage" / "key.lab", "0.0\t4.0\tC:major\n4.0\t28.0\tBb:minor\n")

    def test_the_form_is_kept_and_only_the_voice_sings_the_lead(self):
        made = band_song.whole("t", "lead_flow", "rock")
        self.assertEqual([(kind, a, z) for kind, a, z in made["sections"]], [("intro", 0, 2), ("verse", 2, 6), ("interlude", 6, 8), ("chorus", 8, 12), ("outro", 12, 15)])
        self.assertEqual((made["key"], made["key_name"], made["tempo"], made["bars"]), ("Bbm", "B♭ minor", 120, 15))      # いちばん長い調。平らな音の書き方は、モデルに合わせる
        voice, other, now = [], [], None                                                   # 声部ごとの小節
        for row in made["score"].splitlines():
            if row.startswith("V: ") and "clef" not in row:
                now = voice if row == "V: Vocal" else other
            elif now is not None and not row.startswith("%"):
                bars = row.rstrip("|").split("|")
                now += ["Z"] * int(bars[0][1:] or 1) if bars[0].startswith("Z") and len(bars) == 1 else bars
        self.assertEqual((len(voice), len(other)), (15, 15))
        silent = [k for k, bar in enumerate(voice) if not band_song.re.search(r"[A-Ga-g]", band_song.re.sub(r'"[^"]*"', "", bar))]
        self.assertEqual(silent, [0, 1, 6, 7, 12, 13, 14])
        self.assertEqual([k for k, bar in enumerate(other) if bar != "Z"], [0, 1, 5, 6, 7, 11, 12, 13])   # 歌の無い所だけ、元の主旋律を楽器が弾く。歌が 2 拍早く終わる小節では、3 拍目から
        self.assertTrue(other[5].startswith("z8") and other[11].startswith("z8"))

    def test_a_bar_shared_by_two_sections_goes_to_the_one_with_more_notes(self):
        """サビが弱起で始まり、同じ小節に前の行の終わりが残っているとき (曲 5)。区間の見出しは、音の多いほうに合わせる。"""
        folder, chorus = band_song.V3 / "fs_t" / "lead_flow", self.plan["sections"][1]
        score = band_song.read(folder / "score.json")
        self.plan["sections"][1] = {**chorus, "bar": 6, "start": chorus["start"] - 4, "end": chorus["end"] - 4, "times": [t - 4 for t in chorus["times"]]}
        write(band_song.V3 / "cs_t" / "plan.json", self.plan)
        sung = [{**n, "start": n["start"] - 4, "end": n["end"] - 4} for n in score["sections"][1]["notes"]]
        for early, first in ((1, 6), (2, 5), (3, 5)):                                     # 12 秒からのサビの前に、8 分音符が 1〜3 つ。前の行は、その小節に 2 つ残っている
            score["sections"][1]["notes"] = [{**sung[0], "start": 12 - 0.25 * k, "end": 12.25 - 0.25 * k} for k in range(early, 0, -1)] + sung
            write(folder / "score.json", score)
            self.assertEqual(band_song.whole("t", "lead_flow", "rock")["sections"][1:3], [("verse", 2, first), ("chorus", first, 10)], early)

    def test_every_bar_comes_from_the_map_of_the_song(self):
        """歌の無い所の小節も、歌のある所から延長せず、曲の地図から取る。間奏で拍が 0.1 秒遅れる曲でも、楽器の旋律は、正しい拍に書く (曲 10)。"""
        beats = 0.5 * np.arange(57) + np.where(np.arange(57) >= 48, 0.1, 0.0)             # 後奏が 0.1 秒遅い
        self.map = self.song(beats, [("A", "A")] * 14)
        with mock.patch.object(band_song, "evened", lambda x: x):
            made = band_song.whole("t", "lead_flow", "rock")
        self.assertEqual(len(made["times"]), made["bars"] * 16 + 1 - 16)                  # 楽譜の終わりの 1 小節は、曲の外
        self.assertAlmostEqual(made["times"][13 * 16] - made["times"][11 * 16], 4.1, places=3)
        self.assertAlmostEqual(made["late"], 0.0, delta=0.003)

    def test_a_song_sung_at_double_speed_has_two_bars_for_one(self):
        self.map = self.song(1.0 * np.arange(29), [("A", "E")] * 7)                       # 地図は 60 BPM、歌は 120 BPM の小節で数えている
        given, chords, spans = band_song.bars_of("t", self.plan)
        self.assertEqual((given["tempo"], len(given["sections"][0]["times"])), (120.0, 14 * 16 + 1))
        np.testing.assert_allclose(given["sections"][0]["times"], self.UNIT * np.arange(14 * 16 + 1), atol=1e-3)
        self.assertEqual(([chords[b] for b in (2, 3, 8)], spans), ([["A", "A"], ["E", "E"], ["A", "A"]], [(2, 6), (8, 12)]))

    def told(self, times, counts) -> Path:
        """採譜の拍を書く。times = 拍の時刻 (秒)、counts = 小節の中で何拍目か。"""
        lab = band_song.HERE / "work" / "t" / "_lead" / "sheetsage" / "beat.lab"
        write(lab, "".join(f"{t - EARLY:.3f}\t{c}\t4\t4\n" for t, c in zip(times, counts)))
        return lab

    @staticmethod
    def changing(heads: np.ndarray):
        """heads (秒) で和音が変わる曲の、クロマ。"""
        tones = np.full((12, int(28 * song_map.SR / song_map.HOP)), 0.01)
        for k, a in enumerate(heads):
            tones[[5 * k % 12, (5 * k + 4) % 12], int(a * song_map.SR / song_map.HOP):] += 4.0 ** k
        return mock.patch.object(band_song, "tones", lambda _: (tones / tones.max(0), tones / tones.max(0)))

    def test_the_drums_follow_the_bars_where_the_chords_change(self):
        """地図の小節の頭が 1 拍早い曲 (曲 5・8)。採譜の小節のほうで和音が変わっていれば、そちらで書く。旋律も言葉も同じで、小節線だけが動く。"""
        beats = 0.5 * np.arange(57)
        self.told(beats, [1] + [1 + k % 4 for k in range(56)])                            # 採譜では、はじめの 1 拍は弱起で、0.5 秒から小節が始まる
        made = {}
        for name, first in (("採譜", 0.5), ("地図", 0.0)):
            with self.changing(np.arange(first, 28, 2.0)), mock.patch("builtins.print") as said:
                made[name] = band_song.whole("t", "lead_flow", "rock")
            self.assertIn(f"{name}のほうを使います", said.call_args[0][0])
        told, ours = made["採譜"], made["地図"]
        self.assertEqual((ours["notes"][0]["score"], told["notes"][0]["score"]), (32, 28))                       # Verse の歌い出しは、4 拍目からの弱起になる
        self.assertEqual([(n["pitch"], n["kana"], n["end"] - n["at"]) for n in told["notes"]], [(n["pitch"], n["kana"], n["end"] - n["at"]) for n in ours["notes"]])
        self.assertAlmostEqual(told["times"][0], 0.5, places=2)
        self.assertEqual([told["score"].count(x) for x in ("% verse", "% chorus")], [1, 1])
        rows = told["score"].split("% verse")[1].splitlines()
        self.assertTrue(rows[2].startswith('"Bbm"z16|"Bbm"z12=a4|'), rows[2])                # 弱起の小節は、3 拍休んでから歌う
        self.assertRegex(rows[4], r"^[^z|]+\|[^z|]+z4\|Z")                                  # そこまでは、楽器が元の主旋律を弾く

    def test_no_readable_chord(self):
        """和音が 1 つも読めない曲は、主和音だけを書く。"""
        self.told(0.5 * np.arange(57), [1] + [1 + k % 4 for k in range(56)])
        write(band_song.HERE / "work" / "t" / "_lead" / "sheetsage" / "chord.lab", "0.0\t28.0\tN\n")
        with self.changing(np.arange(0.5, 28, 2.0)), mock.patch("builtins.print"):
            music = [line for line in band_song.whole("t", "lead_flow", "rock")["score"].splitlines() if line.endswith("|")]
        self.assertEqual({name for line in music for name in line.split('"')[1::2]}, {"Bbm"})

    def test_the_same_bars_are_not_measured_again(self):
        self.told(0.5 * np.arange(56), [1 + k % 4 for k in range(56)])
        before = band_song.bars_of("t", self.plan)
        with mock.patch.object(band_song, "tones", side_effect=AssertionError):
            self.assertEqual(band_song.bars_of("t", self.plan), before)

    def test_reading_the_told_bars(self):
        near = lambda got, want: np.testing.assert_allclose(got, want, atol=0.004)  # noqa: E731
        late = 0.5 * np.arange(56) + 0.015                                                # いつも 15 ミリ秒遅く読む採譜。拍の時刻は、地図に合わせる
        found = band_song.told_bars(self.told(late, [1 + k % 4 for k in range(56)]), self.map, 120.0)
        near(found.beats[found.heads[:-1]], 2.0 * np.arange(14))
        half = band_song.told_bars(self.told(1.0 * np.arange(28) + 0.5, [1 + k % 2 for k in range(28)]), self.map, 120.0)         # 半分の速さの 2 拍子と読んだ曲
        near(half.beats[half.heads[:-1]], 2.0 * np.arange(14) + 0.5)
        near(np.diff(half.beats), 0.5)
        double = band_song.told_bars(self.told(1.0 * np.arange(28), [1 + k % 4 for k in range(28)]), self.map, 120.0)            # 採譜の 1 小節が、歌の 2 小節
        near(double.beats[double.heads[:-1]], 2.0 * np.arange(14))
        extra = band_song.told_bars(self.told(0.5 * np.arange(57), [1 + k % 4 for k in range(24)] + [1] + [1 + k % 4 for k in range(32)]), self.map, 120.0)
        near(extra.beats[extra.heads[:-1]], [0, 2, 4, 6, 8, 10, *(12.5 + 2 * np.arange(8))])                                       # 12 秒からの 1 拍だけの小節は、前の小節の余り
        near([extra.unit(5, 15), extra.unit(6, 0)], [11.875, 12.5])
        self.assertIsNone(band_song.told_bars(self.told(0.75 * np.arange(40), [1 + k % 4 for k in range(40)]), self.map, 120.0))  # 小節の長さが合わない
        self.assertIsNone(band_song.told_bars(self.told(0.5 * np.arange(54), [1 + k % 3 for k in range(54)]), self.map, 120.0))   # 3 拍子と読んだ

    def test_small_wobbles_of_the_beats_are_evened(self):
        rng, n = np.random.default_rng(2), np.arange(300)
        strict = 0.4 * n + 0.2
        heard = strict + rng.normal(0, 0.008, 300)
        heard[:3] += 0.06                                                                 # 曲の頭は、読みが外れやすい
        self.assertLess(np.abs(band_song.evened(heard) - strict).max(), 0.004)
        free = strict + 0.15 * np.sin(n / 40)                                             # 人の演奏。大きな揺れには付いていく
        self.assertLess(np.abs(band_song.evened(free + rng.normal(0, 0.008, 300)) - free)[8:-8].max(), 0.03)

    def test_how_late_the_voice_is(self):
        grid = Grid({"tempo": 120.0, "sections": [{"bar": 0, "times": [self.UNIT * u for u in range(16 * 8 + 1)]}]})
        sung = lambda late: {"sections": [{"notes": [{"start": self.UNIT * u + late} for u in range(0, 100, 3)]}]}  # noqa: E731
        for late, guess in ((-0.05, -0.02), (0.0, 0.0), (0.075, 0.05)):                   # 16 分の半分 (62 ミリ秒) より遅くても、見込みがあれば読み違えない
            self.assertAlmostEqual(band_song.off_grid(sung(late), grid, guess), late, places=3)

    def test_the_sheet_is_written_first_and_then_played(self):
        run = lambda *more: mock.patch("sys.argv", ["band_song.py", "t", "--band", "rock", *more])  # noqa: E731
        with run("--write"), mock.patch("builtins.print"):
            band_song.main()
        sheet = band_song.read(band_song.V3 / "fs_t" / "band_flow_rock" / "sheet.json")
        self.assertEqual((sheet["from"], sheet["bars"]), ("lead_flow", 15))

        def play(a):
            self.assertEqual(flash_song.layout("t"), sheet)                               # 書いた楽譜のとおりに弾かせる
            for seed in a.seeds[:2]:                                                      # 3 本のうち 1 本はできなかった
                write(band_song.V3 / "fs_t" / f"{a.name}{a.styles[0]}_{seed}" / "music.wav", "x")
        with run(), mock.patch.object(flash_song, "generate", play), mock.patch.object(flash_song, "layout"), mock.patch.object(band_song, "whole", side_effect=AssertionError):
            band_song.main()
        self.assertEqual(band_song.read(band_song.V3 / "fs_t" / "band_flow_rock" / "takes.json"), {"names": ["band_flow_rock_1", "band_flow_rock_2"]})

    def test_words_and_wishes(self):
        rows = band_song.whole("t", "lead_flow", "rock")["lyrics"].split("\n\n")
        self.assertEqual([r.split("\n")[0].split(" - ")[0] for r in rows], ["[Intro", "[Verse 1", "[Interlude", "[Chorus", "[Outro"])
        self.assertEqual((rows[1].split("\n")[1], rows[2]), ("Verse 1 の行", f"[Interlude - {band_song.BANDS['rock'].brief}]"))      # 短いつなぎには、ソロを頼まない


class Pick(unittest.TestCase):
    @staticmethod
    def take(turbo, small, melody, off, notes=300, sung=0.9, mute=0) -> dict:
        return {"words": {"large-v3-turbo": turbo, "small": small}, "melody": melody, "sung": sung, "off": off, "mute": mute, "notes": notes}

    def test_picks_what_was_picked_by_hand(self):
        """2026-12-27 に、数字を見て手で選んだ 3 曲と同じものを選ぶ。"""
        four = [self.take(.035, .052, .847, 8, 554, mute=10), self.take(.024, .037, .796, 13, 554, mute=6), self.take(.007, .024, .795, 20, 554, mute=10)]
        five = [self.take(.040, .110, .828, 9, 369, mute=3), self.take(.065, .141, .785, 21, 369, mute=1), self.take(.096, .226, .857, 10, 369, mute=2)]
        nine = [self.take(.058, .101, .887, 11, 292, mute=1), self.take(.196, .174, .911, 9, 292, mute=1), self.take(.058, .069, .884, 12, 292, mute=2)]
        self.assertEqual([min(range(3), key=lambda k: band_pick.badness(x[k])) for x in (four, five, nine)], [2, 0, 2])
        self.assertTrue(all(min(map(band_pick.badness, x)) < band_pick.POOR for x in (four, five, nine)))

    def test_a_take_that_does_not_follow_the_score_is_last(self):
        lost, poor = self.take(0.0, 0.0, 0.4, 5), self.take(0.4, 0.4, 0.8, 30)
        self.assertEqual((band_pick.usable(lost), band_pick.usable(poor)), (False, True))
        self.assertGreater(band_pick.badness(lost), band_pick.badness(poor))
        self.assertGreater(band_pick.badness(poor), band_pick.POOR)                       # 使えるが悪いものしか無ければ、作り足す

    def test_an_octave_is_the_same_note(self):
        rate, notes = 100, [{"start": 0.0, "end": 1.0, "pitch": 69}, {"start": 1.0, "end": 2.0, "pitch": 71}]
        f0 = np.r_[np.full(100, 880.0), np.full(50, 440.0), np.zeros(50)]                 # はじめの音は 1 オクターブ上、次の音は半分だけ、違う高さ
        same, live = band_pick.agreement(f0, rate, notes)
        self.assertAlmostEqual(same, 100 / 150, delta=0.02)
        self.assertAlmostEqual(live, 0.75, delta=0.02)


class Join(unittest.TestCase):
    def test_one_lost_line_does_not_move_the_others(self):
        """1 行だけ対応が飛んでも、テンポの線はほとんど動かない。"""
        x = np.arange(0, 120, 0.4)
        y = 1.01 * x + 0.3
        y[100:112] += 1.5
        at = np.array([20.0, 42.0, 100.0])
        self.assertLess(np.abs(band_join.smooth(x, y, at) - (1.01 * at + 0.3)).max(), 0.03)

    def test_finds_how_late_the_band_is(self):
        beats = 1.0 + 0.2 * np.arange(60)
        for late in (-0.03, 0.0, 0.04):
            y = np.zeros((2, int(14 * SR)), np.float32)
            for b in beats[::2]:
                k = int((b + late) * SR)
                y[:, k:k + 600] += np.random.default_rng(0).standard_normal(600).astype(np.float32) * np.linspace(1, 0, 600, dtype=np.float32)
            found, clear = band_join.beat_lag(y, beats)
            self.assertAlmostEqual(found, late, delta=0.012)
            self.assertGreater(clear, 2)

    def test_a_line_lands_on_the_new_beat(self):
        """元の曲の 2〜5 秒の声を、1 % 遅く、0.5 秒あとの曲へ。曲の頭から始まる行も、消えない。"""
        t = np.arange(int(8 * SR)) / SR
        tone = lambda a, b, hz: (np.sin(2 * np.pi * hz * t) * ((t >= a) & (t < b))).astype(np.float32)  # noqa: E731
        voice = np.stack([tone(0.1, 1.0, 440) + tone(2, 5, 660)] * 2) * np.array([[1.0], [0.5]], np.float32)
        here = np.linspace(0, 8, 65)
        for start in (0.5, -0.08):
            there = here * 1.01 + start
            out, laying = band_join.moved(voice, [[0.1, 1.0, [0.1]], [2.0, 5.0, [2.0, 3.0, 4.0]]], here, there, int(9 * SR))
            self.assertTrue(all(abs(rate - 1 / 1.01) < 1e-6 for _, rate in laying))
            loud = np.flatnonzero(np.abs(out[0]) > 0.3) / SR
            gap = int(np.argmax(np.diff(loud)))
            for got, want in zip((loud[0], loud[gap], loud[gap + 1], loud[-1]), (band_join.placed(x, here, there) for x in (0.1, 1.0, 2.0, 5.0))):
                self.assertAlmostEqual(got, max(0.0, want), delta=0.02)
            self.assertAlmostEqual(float(np.abs(out[1]).max() / np.abs(out[0]).max()), 0.5, delta=0.01)      # 左右の置き方は変わらない

    def test_a_beat_too_many_in_the_original(self):
        """元の曲だけにある、余りの 1 拍 (4 秒の所)。その前の弱起から歌い始める行も、その上で長くのばして終わる行も、ほかの音は拍に乗る。"""
        u = np.arange(97)
        here, there = 0.125 * u + np.where(u >= 32, 0.5, 0.0), 0.125 * u
        for starts, end, first in (([4.25, 4.5, 4.75, 5.0, 5.25, 5.5], 6.0, 3.75), ([2.0, 2.25, 2.5, 2.75, 3.0, 3.25, 3.75], 5.5, 2.0), ([3.75], 5.5, 3.75)):
            begin, rate = band_join.laid([starts[0], end, starts], here, there)
            self.assertAlmostEqual(begin, first, places=6)
            if len(starts) > 1:
                self.assertAlmostEqual(rate, 1.0, places=6)
        t = np.arange(int(8 * SR)) / SR                                                   # 長くのばした音は、余りの拍のぶん長いまま。次の行が始まったら、そこで終わる
        voice = np.stack([sum(np.sin(2 * np.pi * hz * t) * ((t >= a) & (t < b)) for a, b, hz in ((2.0, 5.5, 440), (5.75, 7.0, 660)))] * 2).astype(np.float32)
        out, _ = band_join.moved(voice, [[2.0, 5.5, [2.0, 2.25, 2.5, 2.75, 3.0, 3.25, 3.75]], [5.75, 7.0, [5.75, 6.0, 6.25]]], here, there, len(t))
        of = lambda hz, a, b: abs(np.mean(out[0, int(a * SR):int(b * SR)] * np.exp(-2j * np.pi * hz * t[int(a * SR):int(b * SR)])))  # noqa: E731
        self.assertGreater(of(440, 4.9, 5.1), 0.4)
        self.assertLess(of(440, 5.26, 5.46), 0.01)
        self.assertGreater(of(660, 5.3, 5.5), 0.4)

    def test_the_original_catches_up_after_a_beat_too_many(self):
        """元の演奏も重ねるとき。余りの拍が速さの上限を超えても、遅れは次の小節で取り戻す。"""
        u = np.arange(16 * 8 + 1)
        here, there = 0.5 + 0.125 * u + np.where(u >= 32, 1.0, 0.0), 0.5 + 0.125 * u
        piano, rng = np.zeros((2, int(19 * SR)), np.float32), np.random.default_rng(6)
        for at in here[::4]:
            k = int(at * SR)
            piano[:, k:k + 4000] += (rng.standard_normal(4000) * np.exp(-np.arange(4000) / 700)).astype(np.float32)[:piano.shape[1] - k]
        out = band_join.bent(piano, here[::16], there[::16], int(18 * SR))
        found, clear = band_join.beat_lag(out, there[4 * 16:7 * 16:2])
        self.assertAlmostEqual(found, 0.0, delta=0.012)
        self.assertGreater(clear, 2)

    def test_the_original_can_stay_under_the_new_band(self):
        """元の演奏の打鍵が、伸び縮みしたあと、新しい曲の拍の上に来る。元の演奏が拍より 30 ミリ秒遅れて弾いていても。"""
        here = 1.0 + 0.125 * np.arange(16 * 6 + 1)                                        # 120 BPM、6 小節
        there = np.interp(here, [1.0, 7.0, 13.0], [0.5, 6.62, 12.5])                      # 前半は 2 % 遅く、後ろは 2 % 速く
        piano = np.zeros((2, int(14 * SR)), np.float32)
        rng = np.random.default_rng(5)
        for t in here[::4] + 0.03:
            k = int(t * SR)
            piano[:, k:k + 4000] += (rng.standard_normal(4000) * np.exp(-np.arange(4000) / 700)).astype(np.float32)
        band = np.zeros((2, int(13 * SR)), np.float32)
        for t in there[::4]:
            k = int(t * SR)
            band[:, k:k + 4000] += (rng.standard_normal(4000) * np.exp(-np.arange(4000) / 700)).astype(np.float32)[:band.shape[1] - k]
        out, note = band_join.kept(piano, here, there, band)
        self.assertEqual(out.shape, band.shape)
        self.assertTrue(all(-45 <= ms <= -15 for ms in note["moved_ms"]) and note["left_ms"][0] <= 10, note)
        self.assertEqual(note["tuned_cents"], 0)                                          # 音程のない音からは、基準の高さを読まない
        for part in (there[2:48:2], there[50:96:2]):
            found, clear = band_join.beat_lag(out, part)
            self.assertAlmostEqual(found, 0.0, delta=0.012)
            self.assertGreater(clear, 2)

    def test_the_original_is_tuned_to_the_new_band(self):
        """元の演奏の基準が 18 セント高くても、新しい伴奏 (3 セント高い) と同じ高さで重なる。"""
        here = 0.5 + 0.125 * np.arange(16 * 5 + 1)
        tune, rng = [57, 64, 60, 69, 62, 65, 59, 67] * 5, np.random.default_rng(4)

        def played(cents):                                                                # ピアノのように、倍音があって減っていく音。0.25 秒ごとに高さが変わる
            out = np.zeros(int(12 * SR))
            for k, p in enumerate(tune):
                s, t = int((0.5 + 0.25 * k) * SR), np.arange(int(0.9 * SR)) / SR
                hz = 440 * 2 ** ((p - 69 + cents / 100) / 12)
                out[s:s + len(t)] += sum(0.2 / h * np.sin(2 * np.pi * h * hz * t + rng.uniform(0, 6)) * np.exp(-(3 + h) * t) for h in range(1, 7))
            return np.stack([out, out]).astype(np.float32)

        out, note = band_join.kept(played(18), here, here, played(3))
        self.assertAlmostEqual(note["tuned_cents"], -15, delta=2)
        self.assertAlmostEqual(100 * band_join.tuning(out, SR), 3, delta=2)

    def test_a_long_break_keeps_the_tempo(self):
        """歌の無い 20 秒のあいだは、前後の歌から見た時刻の差をつなぐ。直線を延長しない。"""
        x = np.r_[np.arange(10, 40, 0.4), np.arange(60, 90, 0.4)]
        y = x + 0.5 + np.where(x < 50, 0.002 * (x - 40), 0.0)                             # 前半は、わずかに遅れていく
        at = np.arange(2.0, 100, 2.0)
        self.assertLess(np.abs(band_join.smooth(x, y, at) - at - 0.5).max(), 0.07)
        self.assertLess(np.abs(band_join.smooth(x, y, at) - at - 0.5)[(at > 40) & (at < 60)].max(), 0.02)

    def test_a_sheet_without_times_is_still_readable(self):
        """小節の時刻を書いていない、前の楽譜。歌のある区間から延長していた、そのときの時刻を使う。"""
        plan = {"tempo": 120.0, "sections": [{"bar": 3, "times": [6.0 + 0.125 * u for u in range(4 * 16 + 1)]}]}
        with mock.patch.object(band_join, "read", lambda path: plan):
            times = band_join.old_times("t", {"first_bar": 1}, np.arange(0, 7 * 16 + 1))
        np.testing.assert_allclose(times, 2.0 + 0.125 * np.arange(7 * 16 + 1), atol=1e-9)

    def test_lines_are_cut_at_breaths(self):
        notes = [{"start": a, "end": b} for a, b in ((0, 1), (1, 2), (2.05, 3), (3.5, 4), (4, 5))]
        self.assertEqual(band_join.phrases({"sections": [{"notes": notes[:4]}, {"notes": notes[4:]}]}), [[0, 3, [0, 1, 2.05]], [3.5, 5, [3.5, 4]]])

    def test_where_the_chorus_sings(self):
        plan = {"sections": [{"kind": "verse"}, {"kind": "chorus"}, {"kind": "bridge"}, {"kind": "chorus"}]}
        notes = lambda k: [{"start": 10 * k + i, "end": 10 * k + i + 1, "line": 100 * k + i // 2} for i in range(6)]  # noqa: E731
        sections = [{"section": k, "notes": notes(k)} for k in (1, 2, 3)] + [{"section": 4, "notes": []}]
        crowded = lambda *specs: band_join.crowded(list(specs), sections, plan)  # noqa: E731
        self.assertEqual(crowded("flow_altoAv:-11:-0.55:2=-3,302=-5", "flow_sopranoAv:-15:0.35:2=0", "voice_base:-15:0.9:1=0"), {2: (20, 26), 3: (34, 36)})     # 重ね録りの声は、主役と同じ旋律
        self.assertEqual(crowded("flow_altoAv:-11:-0.55"), {2: (20, 26)})                 # 場所を書いていなければ、サビ
        self.assertEqual(crowded(), {})

    def test_which_part_is_in_front(self):
        class Ear:                                                                        # いちばん大きい音の高さを、10 ミリ秒ごとに答える
            def infer_from_audio(self, y, thred):
                rows = np.lib.stride_tricks.sliding_window_view(np.pad(y, 800), 1600)[::160] * np.hanning(1600)
                return np.abs(np.fft.rfft(rows, 16000)).argmax(1).astype(float)
        t = np.arange(int(6 * SR)) / SR
        tone = lambda hz, size: np.stack([size * np.sin(2 * np.pi * hz * t)] * 2).astype(np.float32)  # noqa: E731
        lead = tone(440, 0.2)
        whole = lead + tone(330, 1.0) * (t < 2.5) * (t >= 1) + tone(554, 1.0) * (t >= 4)
        with mock.patch("f0_track._model", lambda: Ear()):
            found = band_join.in_front(whole, lead, {1: (0.0, 3.0), 2: (3.0, 6.0), 3: (3.0, 3.9)})
        self.assertEqual([found[k][1] for k in (1, 2)], ["alto", "soprano"])
        for k, share in ((1, 0.5), (2, 1 / 3), (3, 1.0)):
            self.assertAlmostEqual(found[k][0], share, delta=0.03)

    def test_a_chorus_that_covers_the_lead_is_turned_down(self):
        """仕上げのあとで主役が埋もれているサビだけ、前に出ているパートを下げて混ぜ直す (曲 9)。"""
        import soundfile
        n, units = int(8 * SR), 0.125 * np.arange(65)
        t = np.arange(n) / SR
        tone = lambda hz: np.stack([0.1 * np.sin(2 * np.pi * hz * t)] * 2).astype(np.float32)  # noqa: E731
        lines = lambda *spans: [{"start": a, "end": b, "pitch": 69, "kana": "あ", "line": 0} for a, b in spans]  # noqa: E731
        score = {"sections": [{"section": 1, "notes": lines((0.5, 1.5), (1.5, 3.0))}, {"section": 2, "notes": lines((4.0, 5.0), (5.0, 7.0))}]}
        heard = iter([{2: (0.70, "alto")}, {2: (0.76, "alto")}, {2: (0.85, "alto")}])
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            write(base / "work" / "t" / "song_v6" / "mix.json", {"voice": "v", "harmony": ["flow_altoAv:-11:-0.55:2=-3", "flow_sopranoAv:-15:0.35:2=0"]})
            write(base / "v3" / "cs_t" / "plan.json", {"sections": [{"label": "Verse 1", "kind": "verse"}, {"label": "Chorus", "kind": "chorus"}]})
            write(base / "v3" / "fs_t" / "band_flow_rock" / "layout.json", {"tempo": 120})
            with mock.patch.object(band_join, "HERE", base), mock.patch.object(band_join, "V3", base / "v3"), \
                    mock.patch.object(band_join, "timeline", lambda *_: (units, units, np.zeros((2, n), np.float32), {})), \
                    mock.patch.object(band_join, "in_front", lambda *_: next(heard)), mock.patch("mixdown.score_of", lambda *_: score), \
                    mock.patch("produce.voices_of", lambda *_: (tone(440), [("flow_altoAv", tone(330)), ("flow_sopranoAv", tone(550))], [])), \
                    mock.patch("produce.produce", lambda lead, others, backing, *_, **__: (lead + others, [lead + others, backing], {"lufs": -14.0})), \
                    mock.patch("sys.argv", ["band_join.py", "t", "--of", "song_v6", "--band", "rock", "--out", "new"]), mock.patch("builtins.print"):
                band_join.main()
            made = band_join.read(base / "work" / "t" / "new" / "mix.json")
            sung, _ = soundfile.read(str(base / "work" / "t" / "new" / "vocals.wav"))
        self.assertEqual((made["eased"], made["astray"]), ({"2 alto": -4.0}, []))
        of = lambda hz, a, b: 2 * abs(np.mean(sung[int(a * SR):int(b * SR), 0] * np.exp(-2j * np.pi * hz * t[int(a * SR):int(b * SR)])))  # noqa: E731
        for hz, verse, chorus in ((330, 0.1, 0.1 * 10 ** (-4 / 20)), (440, 0.1, 0.1), (550, 0.1, 0.1)):
            self.assertAlmostEqual(of(hz, 1.0, 2.5), verse, delta=0.002)
            self.assertAlmostEqual(of(hz, 4.5, 6.5), chorus, delta=0.002)

    def test_a_song_cut_short_fades_out(self):
        n = int(10 * SR)
        steady = np.random.default_rng(1).standard_normal((2, n)).astype(np.float32) * 0.1
        faded = band_join.ended(steady)
        self.assertLess(np.abs(faded[:, -100:]).max(), 1e-3)
        np.testing.assert_array_equal(faded[:, :int(6.9 * SR)], steady[:, :int(6.9 * SR)])
        rung = steady * np.exp(-np.arange(n) / SR).astype(np.float32)                     # 自然に消えていれば、触らない
        self.assertIs(band_join.ended(rung), rung)


class Position(unittest.TestCase):
    def test_finds_the_part_that_is_out_of_place(self):
        rate, rng = 100, np.random.default_rng(3)
        tune = np.repeat(rng.integers(60, 76, 240), 25)                                   # 0.25 秒ずつの旋律、60 秒
        hz = 440 * 2 ** ((tune - 69) / 12.0)
        mine = np.r_[np.zeros(3), hz][:len(hz)]                                            # 30 ミリ秒遅い
        rows = band_check.lags(mine, hz, rate)
        self.assertEqual((len(rows), {r[1] for r in rows}), (6, {30}))
        self.assertTrue(all(r[2] - r[3] <= band_check.ASTRAY for r in rows))
        lost = mine.copy()
        lost[2000:3000] = mine[1980:2980]                                                 # 20〜30 秒だけ、さらに 0.2 秒遅い
        rows = band_check.lags(lost, hz, rate)
        self.assertEqual([r[0] for r in rows if r[2] - r[3] > band_check.ASTRAY], [20.0])


if __name__ == "__main__":
    unittest.main()
