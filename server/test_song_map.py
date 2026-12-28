"""Tests of song_map on a small synthetic song whose bars, chords, key and sections are known.

    venv\\Scripts\\python.exe -m unittest test_song_map        (about 20 s, CPU only)
"""
import unittest

import numpy as np

import song_map
from music_key import SHARP, KeyRegion
from song_map import BEATS, SR, Bar, LyricBlock, SongMap, analyze, kind_of, place, sections

TEMPO = 120.0
BEAT = 60.0 / TEMPO
ROOT = {name: i for i, name in enumerate(SHARP)}
VERSE = ["Em", "C", "G", "D"] * 2
CHORUS = ["C", "D", "Bm", "Em", "C", "D", "G", "G"]
#        name      chords       loudness
FORM = [("intro", ["G"] * 4, 0.12), ("verse", VERSE, 0.2), ("chorus", CHORUS, 0.6),
        ("verse", VERSE, 0.2), ("chorus", CHORUS, 0.6), ("outro", ["G"] * 4, 0.12)]


def triad(name: str) -> tuple:
    minor = name.endswith("m")
    root = ROOT[name.rstrip("m")]
    return root, (root + (3 if minor else 4)) % 12, (root + 7) % 12


def synth(shift: int = 0) -> np.ndarray:
    """The song: chords, a bass note, kick on 1 and 3, snare on 2 and 4, and eighth-note hats in the choruses."""
    rng = np.random.default_rng(0)
    bars = [(kind, chord, loud) for kind, chords, loud in FORM for chord in chords]
    samples = int(round(BEAT * SR))
    y = np.zeros(len(bars) * BEATS * samples)
    t = np.arange(BEATS * samples) / SR
    decay = np.exp(-np.arange(samples // 2) / SR * 30)
    for b, (kind, chord, loud) in enumerate(bars):
        at = b * BEATS * samples
        notes = triad(chord)
        for k, pitch in enumerate([36 + notes[0]] + [60 + n for n in notes]):
            f = 440.0 * 2 ** ((pitch + shift - 69) / 12)
            tone = sum(np.sin(2 * np.pi * f * h * t) / h ** 1.5 for h in range(1, 6))
            y[at:at + len(t)] += loud * (0.5 if k == 0 else 0.3) * tone * np.exp(-t * 0.6)
        for beat in range(BEATS):
            here = at + beat * samples
            thump = np.sin(2 * np.pi * 60 * np.arange(len(decay)) / SR) * decay * 2.0
            hiss = rng.normal(size=len(decay)) * decay * 0.6
            y[here:here + len(decay)] += loud * (thump if beat % 2 == 0 else hiss)
            if kind == "chorus":
                y[here + samples // 2:here + samples // 2 + len(decay)] += loud * hiss * 0.5
    return y / np.abs(y).max() * 0.8


class MetreTest(unittest.TestCase):
    """A song in 3/4 must not be laid on bars of four beats."""

    @staticmethod
    def confidence(beats_per_chord: int, pickup: int = 0) -> tuple:
        rng = np.random.default_rng(1)
        chords = [np.isin(np.arange(12), triad(name)).astype(float) for name in ("Em", "C", "G", "D")]
        chroma = np.array([chords[2]] * pickup + [chords[b // beats_per_chord % 4] for b in range(160)]).T
        chroma = chroma + rng.uniform(0, 0.35, chroma.shape)
        quiet = rng.uniform(0, 0.1, (4, chroma.shape[1]))
        return song_map._bar_lines(chroma / np.linalg.norm(chroma, axis=0), quiet, quiet[0], quiet[3])[1:]

    def test_only_four_beats_give_confidence(self) -> None:
        for pickup in range(3):
            for beats, four in ((4, True), (8, True), (2, None), (3, False), (6, False)):
                sure, strong = self.confidence(beats, pickup)
                if four is not None:
                    self.assertEqual(sure > 0.15, four, (beats, pickup, sure))
                self.assertEqual(strong > 0.15, four is not False, (beats, pickup, strong))


class ToldTest(unittest.TestCase):
    """The chords come before the bar line (anticipation), so beat 4 looks like the first one. The bar lines of the transcription settle it."""

    def test_the_transcription_settles_an_unsure_bar_line(self) -> None:
        rng = np.random.default_rng(1)
        chords = [np.isin(np.arange(12), triad(name)).astype(float) for name in ("Em", "C", "G", "D", "Am", "B")]
        chroma = np.array([chords[(b + 1) // 4 % 6] for b in range(160)]).T + rng.uniform(0, 0.35, (12, 160))
        chroma, quiet = chroma / np.linalg.norm(chroma, axis=0), rng.uniform(0, 0.1, (4, 160))
        kick, snare = ((np.arange(160) % 2 == k) * 1.0 + rng.uniform(0, 0.3, 160) for k in (0, 1))
        beats = 0.3 + 0.4 * np.arange(161)
        lines = lambda told: song_map._bar_lines(chroma, quiet, kick, snare, told=told)[0]  # noqa: E731
        self.assertEqual(lines(None)[0] % BEATS, 3)
        self.assertEqual(lines(song_map._told(beats, beats[:-1:BEATS] + 0.02))[0] % BEATS, 0)

    def test_told_beats(self) -> None:
        beats = 0.5 * np.arange(9)
        np.testing.assert_array_equal(np.flatnonzero(song_map._told(beats, (0.02, 2.05, 2.75, 3.9))), [0, 4])     # 2.75 falls between two beats; 3.9 is the end of the last one
        self.assertFalse(song_map._told(beats, ()).any())


class HalfBarTest(unittest.TestCase):
    """The chords change on beats 1 and 3 alike: the strong beats are clear, but not which of them begins the bar."""

    def test_the_other_half_can_be_chosen(self) -> None:
        rng = np.random.default_rng(1)
        chords = [np.isin(np.arange(12), triad(name)).astype(float) for name in ("Em", "C", "G", "D", "Am", "B")]
        chroma = np.array([chords[(b + 1) // 2 % 6] for b in range(161)]).T + rng.uniform(0, 0.35, (12, 161))
        quiet = rng.uniform(0, 0.1, (4, 161))
        first, other = (song_map._bar_lines(chroma / np.linalg.norm(chroma, axis=0), quiet, quiet[0], quiet[3], other_half=half) for half in (False, True))
        self.assertLess(first[1], 0.5)
        self.assertGreater(first[2], 0.9)
        self.assertEqual({first[0][0], other[0][0]}, {1, 3})
        self.assertEqual((first[1:], set(np.diff(other[0]))), (other[1:], {BEATS}))


class MovedBarLineTest(unittest.TestCase):
    """Half a bar inserted in the middle of a song (or one beat lost by the beat tracker) moves every later bar line."""
    VERSES = [["Em", "C", "G", "D", "Em", "C", "Am", "B"], ["C", "D", "Bm", "Em", "C", "D", "G", "G"],
              ["Am", "Em", "F", "C", "Dm", "Am", "E", "E"], ["F", "G", "Em", "Am", "F", "G", "C", "C"]]

    @staticmethod
    def lines(form, extra: int = 0, at: int = 0, pickup: int = 0, late: int = -1):
        """The bar lines found in a song of 8-bar sections; from bar `at` on, everything comes `extra` beats later.
        late: the section whose chords always change in the middle of the bar instead of on its first beat."""
        rng = np.random.default_rng(3)
        chords = [name for section in form for name in MovedBarLineTest.VERSES[section]]
        beats = [(chords[0], 3)] * pickup
        for b, name in enumerate(chords):
            if b == at:
                beats += [(chords[b - 1], 1)] * extra
            before = chords[b - 1] if b and form[b // 8] == late else name
            beats += [(before, 0), (before, 1), (name, 2), (name, 3)]
        if extra < 0:
            del beats[pickup + at * BEATS + extra:pickup + at * BEATS]
        chroma = np.array([np.isin(np.arange(12), triad(name)).astype(float) for name, _ in beats]).T
        chroma = chroma + rng.uniform(0, 0.35, chroma.shape)
        place_in_bar = np.array([k for _, k in beats])
        kick, snare = ((place_in_bar % 2 == k) + rng.uniform(0, 0.3, len(beats)) for k in (0, 1))
        bands = np.array([[4.0 * (len(form) * b // len(beats) % 2)] * 4 for b in range(len(beats))]).T
        return song_map._bar_lines(chroma / np.linalg.norm(chroma, axis=0), bands + rng.uniform(0, 1, bands.shape), kick, snare)[0]

    def test_steady_songs_keep_their_bars(self) -> None:
        for form in ([0, 1, 0, 1, 2, 1], [0, 1, 2, 3, 0, 1, 2, 3], [0, 0, 1, 1, 2, 3]):
            for pickup in (0, 1, 3):
                heads = self.lines(form, pickup=pickup)
                self.assertEqual((heads[0], set(np.diff(heads))), (pickup, {BEATS}), (form, pickup))

    def test_half_a_bar_moves_the_later_bars(self) -> None:
        for at in (16, 24):
            for extra in (2, -1, 1):
                heads = self.lines([0, 1, 0, 1, 2, 1], extra=extra, at=at)
                late = heads[heads > at * BEATS + 2 * BEATS]
                self.assertEqual(set((late - extra) % BEATS), {0}, (at, extra))
                self.assertEqual(set(heads[:at - 2] % BEATS), {0}, (at, extra))
                gaps = np.diff(heads)
                self.assertEqual((gaps != BEATS).sum(), 1, (at, extra))
                self.assertLessEqual(abs(int(np.flatnonzero(gaps != BEATS)[0]) + 1 - at), 1, (at, extra))

    def test_a_section_with_chord_changes_in_mid_bar_moves_nothing(self) -> None:
        for form in ([0, 1, 0, 1, 2, 1], [0, 0, 1, 0, 0, 1], [0, 2, 3, 1, 0, 2, 3, 1]):
            heads = self.lines(form, late=1)
            self.assertEqual((heads[0], set(np.diff(heads))), (0, {BEATS}), form)

    def test_time_jumps_over_the_extra_beats(self) -> None:
        beats = np.arange(100) * BEAT
        heads = np.concatenate([np.arange(10) * BEATS, 42 + np.arange(12) * BEATS])
        song = SongMap(50.0, TEMPO, beats, heads, [], [], np.eye(1), 1.0)
        self.assertAlmostEqual(song.time(9), 36 * BEAT)
        self.assertAlmostEqual(song.time(9.75), 39 * BEAT)
        self.assertAlmostEqual(song.time(10), 42 * BEAT)
        self.assertAlmostEqual(song.time(11.5), 48 * BEAT)
        self.assertLess(song.bar_at(41 * BEAT), 10)
        for bar in (0, 3.25, 9.5, 10, 17.75):
            self.assertAlmostEqual(song.bar_at(song.time(bar)), bar)

    def test_sixteenths_of_a_shuffle(self) -> None:
        heads = np.arange(6) * BEATS
        straight, swung = (SongMap(10.0, TEMPO, np.arange(21) * BEAT, heads, [], [], np.eye(1), 1.0, swung=feel) for feel in (False, True))
        self.assertAlmostEqual(straight.unit(1, 6), 5.5 * BEAT)
        self.assertAlmostEqual(swung.unit(1, 6), (5 + 2 / 3) * BEAT)
        for u in range(0, 17, 4):
            self.assertAlmostEqual(swung.unit(2, u), straight.unit(2, u))
        inside = np.array([swung.unit(0, u) for u in range(5)]) / BEAT
        self.assertEqual([int(np.abs(inside - heard).argmin()) for heard in (0.0, 1 / 3, 0.5, 2 / 3, 0.75, 1.0)], [0, 1, 2, 2, 2, 4])


def section_starts() -> dict:
    starts, bar = {}, 0
    for kind, chords, _ in FORM:
        starts.setdefault(kind, []).append(bar)
        bar += len(chords)
    return starts


class FromAudio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.song = analyze(synth())

    def test_bars_follow_the_beat(self):
        self.assertIsNotNone(self.song)
        self.assertAlmostEqual(self.song.tempo, TEMPO, delta=2.0)
        offsets = [(bar.start / (BEATS * BEAT)) % 1.0 for bar in self.song.bars]
        self.assertLess(max(min(o, 1 - o) for o in offsets), 0.06)            # every bar starts on a real bar line

    def test_key_and_chords(self):
        self.assertEqual({bar.key.family for bar in self.song.bars}, {ROOT["G"]})     # G major or its relative E minor
        written = [chord for _, chords, _ in FORM for chord in chords]
        lead = round(self.song.bars[0].start / (BEATS * BEAT))
        right = sum(bar.chords == (written[lead + k],) * 2 for k, bar in enumerate(self.song.bars)
                    if lead + k < len(written))
        self.assertGreaterEqual(right / len(self.song.bars), 0.9)

    def test_choruses_are_loud_and_start_at_a_change(self):
        lead = round(self.song.bars[0].start / (BEATS * BEAT))
        for start in section_starts()["chorus"]:
            bars = self.song.bars[start - lead:start - lead + 8]
            self.assertGreater(min(b.level for b in bars), -song_map.QUIET_DB)
            self.assertGreater(bars[0].novelty, 0.5)

    def test_lyrics_go_to_their_sections(self):
        verse, chorus = [9, 8, 9, 8], [7, 8, 7, 8]
        blocks = [LyricBlock(label, ["la"] * 4, morae) for label, morae in
                  [("Verse 1", verse), ("Chorus", chorus), ("Verse 2", verse), ("Chorus", chorus)]]
        placed, _ = place(self.song, blocks)
        lead = round(self.song.bars[0].start / (BEATS * BEAT))
        starts = section_starts()
        self.assertEqual([p.bar + lead for p in placed],
                         [starts["verse"][0], starts["chorus"][0], starts["verse"][1], starts["chorus"][1]])
        self.assertEqual({p.bars for p in placed}, {8})

    def test_sections_are_the_ones_of_the_form(self):
        lead = round(self.song.bars[0].start / (BEATS * BEAT))
        found = sections(self.song)
        self.assertEqual([s.bar + lead for s in found if s.bar], sorted(sum(section_starts().values(), []))[1:])
        intro, verse, chorus, verse_again, chorus_again, outro = [s.part for s in found]
        self.assertEqual((verse, chorus), (verse_again, chorus_again))
        self.assertEqual(len({intro, verse, chorus}), 3)

    def test_beats_from_the_sheet_are_used_as_they_are(self):
        """拍を渡すと、音から探さない。4 拍より長い小節があってもよく、和音は渡した小節ごとに読む。"""
        whole = synth()
        y = whole[:int(24 * BEATS * BEAT * SR)]
        beats = BEAT * np.arange(24 * BEATS + 1)
        heads = [h for h in range(0, 24 * BEATS + 1, BEATS) if h != 40]                      # 1 か所だけ、8 拍の小節
        song = analyze(y, sheet=(tuple(beats), tuple(heads)))
        np.testing.assert_allclose(song.beats, beats)
        self.assertEqual((list(song.heads), len(song.bars)), (heads, 23))
        self.assertAlmostEqual(song.tempo, TEMPO, places=3)
        self.assertAlmostEqual(song.confidence, 22 / 23)
        written = [chord for _, chords, _ in FORM for chord in chords]
        self.assertGreaterEqual(np.mean([song.bars[k].chords == (written[k],) * 2 for k in range(9)]), 0.8)

    def test_time_and_bar_are_inverse(self):
        for bar in (0, 3.25, 10.5, len(self.song.bars) - 1):
            self.assertAlmostEqual(self.song.bar_at(self.song.time(bar)), bar, places=6)


class RealSpeedTest(unittest.TestCase):
    """A fast song is tracked at half its speed. If the tracked beats are the off-beats, the chords change between them."""

    @staticmethod
    def speed(offset: float) -> int:
        """Chords that change every 1.4 s, `offset` seconds after a tracked beat; the tracked beats are 0.7 s apart (86 BPM)."""
        frames = np.arange(int(80 * SR / song_map.HOP)) * song_map.HOP / SR
        chords = np.array([np.isin(np.arange(12), triad(name)).astype(float) for name in ("Em", "C", "G", "D")])
        chroma = chords[((frames - offset) // 1.4).astype(int) % 4].T + 0.05
        beats, faster = song_map._real_speed(chroma, np.arange(0.0, 79.0, 0.7))
        assert len(beats) == (113 if faster == 1 else 225), (len(beats), faster)
        return faster

    def test_only_chords_between_the_beats_double_the_speed(self) -> None:
        self.assertEqual([self.speed(offset) for offset in (0.0, 0.7, 0.35, 1.05)], [1, 1, 2, 2])


class WithoutAudio(unittest.TestCase):
    def test_silence_and_short_audio_give_none(self):
        self.assertIsNone(analyze(np.zeros(SR * 5)))
        self.assertIsNone(analyze(np.zeros(SR * 5), loose=True))

    def test_music_without_a_beat_still_has_sections(self):
        t = np.arange(SR * 20) / SR
        pad = lambda *notes: sum(np.sin(2 * np.pi * 440 * 2 ** ((n - 69) / 12) * t) for n in notes)  # noqa: E731
        song = analyze(np.concatenate([pad(60, 64, 67) * 0.05, pad(65, 69, 72) * 0.3]), loose=True)
        self.assertEqual(song.tempo, 0.0)
        starts = [song.time(s.bar) for s in sections(song)]
        self.assertTrue(any(abs(s - 20.0) <= 2.0 for s in starts), starts)       # where the chord and the loudness change

    STARTS, LEVELS, BARS = [0, 8, 16, 24, 36, 45, 61], [-5, -5, 0, -11, -7, 0, -13], 66

    def starts_found(self, seed: int, spoil=None, levels=None, cymbals: bool = False) -> np.ndarray:
        """The novelty of an invented song whose sections begin at STARTS. spoil(bar, beats, flow, rng) breaks the last bar of a section."""
        rng, n = np.random.default_rng(seed), self.BARS
        flow, beats = np.zeros((n, 48)), np.zeros((n, BEATS))
        for a, b, loud in zip(self.STARTS, [*self.STARTS[1:], n], levels or self.LEVELS):
            flow[a:b], beats[a:b] = rng.standard_normal((4, 48))[np.arange(b - a) % 4], loud
        for bar in (7, 15, 35) if spoil else ():
            spoil(bar, beats, flow, rng)
        flow -= flow.mean(0)
        flow /= np.linalg.norm(flow, axis=1, keepdims=True)
        bands = (beats[:, :, None] + rng.normal(0, 0.3, (n, BEATS, 4))) / 10
        high = beats + rng.normal(0, 0.3, (n, BEATS))
        if cymbals:
            high[self.STARTS] += [9, 6, 3, 1]
        return song_map._novelty(bands, high, beats.mean(1), flow @ flow.T, beats.mean(1), [0] * 45 + [1] * 21, [False] * n)

    def check_starts(self, message: str, clear: int, **how) -> None:
        """Wherever a section is found it must be found in the right bar, and at least `clear` of the 6 must be found in every song."""
        for seed in range(6):
            found = self.starts_found(seed, **how)
            near = [found[bar - 1:bar + 2] for bar in self.STARTS[1:]]
            seen = [(bar, x) for bar, x in zip(self.STARTS[1:], near) if x.max() > song_map.OFF_EDGE]
            self.assertGreaterEqual(len(seen), clear, f"{message}: seed {seed}: {np.round(near, 2).tolist()}")
            for bar, x in seen:
                self.assertEqual(int(np.argmax(x)), 1, f"{message}: seed {seed}, bar {bar}: {x.round(2)}")

    def test_the_last_bar_of_a_section_is_not_the_first_of_the_next(self):
        """The bar before a chorus often breaks the pattern. It changes as much as the chorus itself, and the singer came in a bar early."""
        def softer(bar, beats, flow, rng):                                    # other chords, and the band holds back
            flow[bar], beats[bar] = rng.standard_normal(48), beats[bar] - 4

        def stop(bar, beats, flow, rng):                                      # a hit on the first beat, then silence
            flow[bar], beats[bar, 1:] = rng.standard_normal(48), beats[bar, 1:] - 20

        def fill(bar, beats, flow, rng):                                      # drums that grow through the bar
            flow[bar], beats[bar] = rng.standard_normal(48), beats[bar] + [0, 1, 3, 6]

        for spoil in (None, softer, stop, fill):
            self.check_starts(spoil.__name__ if spoil else "plain", 5, spoil=spoil)

    def test_sections_of_a_song_that_is_equally_loud_throughout(self):
        self.check_starts("only the chords and the cymbals change", 5, levels=[0] * 7, cymbals=True)

    def test_every_bar_belongs_to_one_section(self):
        for n in (1, 7, 40):
            found = sections(self.flat_song(n))
            self.assertEqual([s.bar for s in found], [0] + list(np.cumsum([s.bars for s in found]))[:-1])
            self.assertEqual(sum(s.bars for s in found), n)

    def test_kind_of(self):
        for label, kind in {"Verse 1": "verse", "Chorus": "chorus", "Pre-Chorus": "pre", "サビ": "chorus",
                            "Aメロ": "verse", "Bridge": "bridge", "Outro": "outro", "Final Chorus": "chorus",
                            "Intro": "intro", "Hook": "chorus", "ブロック": "verse"}.items():
            self.assertEqual(kind_of(label), kind, label)

    def flat_song(self, n: int) -> SongMap:
        """A song where nothing changes: the placement has only the order and the singing speed to go by."""
        beats = np.arange(n * BEATS + 1) * BEAT
        key = KeyRegion(0.0, n * BEATS * BEAT, ROOT["G"], "major")
        bars = [Bar(k * BEATS * BEAT, (k + 1) * BEATS * BEAT, ("G", "G"), key, 0.0, 0.0) for k in range(n)]
        return SongMap(n * BEATS * BEAT, TEMPO, beats, np.arange(n + 1) * BEATS, bars, [], np.eye(n), 1.0)

    def test_sections_keep_their_order_and_do_not_overlap(self):
        blocks = [LyricBlock(f"Verse {k}", ["la"] * 4, [9] * 4) for k in range(3)]
        placed, _ = place(self.flat_song(40), blocks)
        for a, b in zip(placed, placed[1:]):
            self.assertLessEqual(a.bar + a.bars, b.bar)

    def test_a_chorus_that_goes_on_is_sung_twice(self):
        """Verse, chorus, verse (8 bars each), then the chorus is played twice (8 + 8) before a quiet end. The lyrics hold it once."""
        def song(last_level: float = 0.0, last_chords: int = 1) -> SongMap:
            made = self.flat_song(44)
            part = [0] * 8 + [1] * 8 + [0] * 8 + [1] * 8 + [last_chords] * 8 + [2] * 4
            for k, bar in enumerate(made.bars):
                bar.level = bar.bright = last_level if 32 <= k < 40 else (-8.0, 0.0, -10.0)[part[k]]
                bar.novelty = float(k in (8, 16, 24, 40))
            made.similarity = np.array([[float(x == y and (a - b) % 8 == 0) for b, y in enumerate(part)] for a, x in enumerate(part)])
            return made
        blocks = [LyricBlock(name, ["la"] * 4, [14] * 4) for name in ("Verse 1", "Chorus", "Verse 2", "Chorus")]
        where = lambda *a, **k: [(p.bar, p.bars, p.bars_per_line, p.times) for p in place(*a, **k)[0]]  # noqa: E731
        once = [(0, 8, 2, 1), (8, 8, 2, 1), (16, 8, 2, 1), (24, 8, 2, 1)]
        self.assertEqual(where(song(), blocks), once[:3] + [(24, 16, 2, 2)])
        self.assertEqual(where(song(), blocks, repeat=False), once)
        self.assertEqual(where(song(last_level=-6.0), blocks), once)              # it goes on, but as a quiet interlude
        self.assertEqual(where(song(last_chords=3), blocks), once)                # as loud, but another part of the song

    def test_an_interlude_in_the_lyrics_is_left_free(self):
        """The same music all the way, sections every 4 bars: only the lyrics say that nobody sings between the verses."""
        song = self.flat_song(32)
        for k, bar in enumerate(song.bars):
            bar.novelty = float(k % 4 == 0)
        verse = lambda rest: LyricBlock("Verse", ["la"] * 4, [10] * 4, after_rest=rest)  # noqa: E731
        first, second = place(song, [verse(True), verse(True)])[0]
        self.assertGreaterEqual(first.bar, 2)
        self.assertGreaterEqual(second.bar - first.bar - first.bars, 4)
        first, second = place(song, [verse(True), verse(False)])[0]
        self.assertEqual(second.bar, first.bar + first.bars)

    def test_nobody_sings_over_the_last_chord_but_a_quiet_verse_is_sung(self):
        song = self.flat_song(24)                                                 # quiet verse, chorus, outro, a low chord that rings
        for k, bar in enumerate(song.bars):
            bar.level = bar.bright = -20.0 if k < 8 else 0.0 if k < 16 else -4.0
            bar.novelty = float(k in (8, 16, 20))
        for bar in song.bars[20:]:
            bar.bright = -30.0
        blocks = [LyricBlock("Verse", ["la"] * 4, [14] * 4), LyricBlock("Chorus", ["la"] * 4, [14] * 4), LyricBlock("Outro", ["la"] * 2, [6] * 2)]
        verse, chorus, outro = place(song, blocks)[0]
        self.assertEqual((verse.bar, chorus.bar), (0, 8))
        self.assertGreaterEqual(outro.bar, 16)
        self.assertLessEqual(outro.bar + outro.bars, 20)

    def test_too_many_lyrics_give_none(self):
        blocks = [LyricBlock(f"Verse {k}", ["la"] * 8, [16] * 8) for k in range(6)]
        self.assertIsNone(place(self.flat_song(12), blocks))


if __name__ == "__main__":
    unittest.main()
