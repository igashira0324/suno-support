"""Tests of the tempo and beat tracking on synthetic drums (CPU, a few seconds)."""
import unittest
from unittest import mock

import numpy as np

import beats
from beats import RATE, smoothed, track


def drums(tempo, seconds: float, quiet=(0.0, 0.0), hats: bool = True, seed: int = 0, offbeat: float = 0.5) -> tuple:
    """Kick on 1 and 3, snare on 2 and 4, eighth-note hats. tempo: a number, or a function of the beat number.

    Between quiet[0] and quiet[1] seconds only a soft hat is left, 30 dB down. offbeat: where in the beat the second hat falls
    (2/3 in a shuffle). Returns (audio, beat times).
    """
    rng = np.random.default_rng(seed)
    times, t, n = [], 0.4, 0
    while t < seconds - 0.2:
        times.append(t)
        t += 60.0 / (tempo(n) if callable(tempo) else tempo)
        n += 1
    y = rng.normal(size=int(seconds * RATE)) * 0.001
    decay = np.exp(-np.arange(int(0.09 * RATE)) / RATE * 40)
    kick = np.sin(2 * np.pi * 70 * np.arange(len(decay)) / RATE) * decay
    kick[:int(0.004 * RATE)] += 0.4 * rng.normal(size=int(0.004 * RATE))           # the click of the beater
    for k, at in enumerate(times):
        soft = 0.03 if quiet[0] <= at < quiet[1] else 1.0
        hit = kick if k % 2 == 0 else rng.normal(size=len(decay)) * decay * 0.4
        i = int(at * RATE)
        y[i:i + len(decay)] += soft * hit[:max(0, len(y) - i)]
        if hats and k + 1 < len(times):
            j = int((at + offbeat * (times[k + 1] - at)) * RATE)
            y[j:j + len(decay)] += soft * 0.15 * rng.normal(size=len(decay)) * decay
    return y, np.array(times)


def pushed(tempo: float, seconds: float, early: tuple, soft: float = 0.15) -> tuple:
    """A piano piece in strict time: bass on the beat, chords on the beat and between.

    From early[0] to early[1] seconds every chord comes half a beat early and hides the soft bass: the off-beats are the louder ones.
    """
    rng, step = np.random.default_rng(0), 60.0 / tempo
    times = 0.4 + step * np.arange(int((seconds - 0.8) / step))
    y = rng.normal(size=int(seconds * RATE)) * 0.001
    t = np.arange(int(0.25 * RATE)) / RATE

    def strike(at: float, hz: float, loud: float) -> None:
        tone = sum(np.sin(2 * np.pi * hz * h * t) / h for h in (1, 2, 3, 4)) * np.exp(-14 * t) * loud
        i = int(at * RATE)
        y[i:i + len(t)] += tone[:max(0, len(y) - i)]

    for at in times:
        push = early[0] <= at < early[1]
        strike(at, 110.0, soft if push else 1.0)
        strike(at - step / 2 if push else at, 440.0 * 2 ** (rng.integers(0, 12) / 12), 1.0)
        if not push:
            strike(at + step / 2, 523.0, 0.3)
    return y, times


def club(tempo: float, seconds: float, alone: tuple, late: float = 0.25, human: float = 0.0) -> tuple:
    """A dance track made by a machine. From alone[0] to alone[1] seconds the drums stop, and only a synth is left, which plays between the beats.

    late: where in the beat the synth plays. human: how far (s) a player strays from the grid.
    """
    y, times = drums(tempo, seconds)
    rng, step, t = np.random.default_rng(5), 60.0 / tempo, np.arange(int(0.2 * RATE)) / RATE
    y[int(alone[0] * RATE):int(alone[1] * RATE)] *= 0.001
    for k, at in enumerate(times):
        if alone[0] <= at < alone[1] - step:
            tone = sum(np.sin(2 * np.pi * 330 * 2 ** (rng.integers(0, 12) / 12) * h * t) / h for h in (1, 2, 3)) * np.exp(-9 * t) * 0.5
            i = int((at + late * step) * RATE)
            y[i:i + len(t)] += tone
    if human:                                                                     # the same music, played by hand: every moment is moved a little
        n = np.arange(len(y))
        sway = np.interp(n / RATE, np.arange(0, seconds + 1, 0.8), rng.normal(size=len(np.arange(0, seconds + 1, 0.8))) * human)
        y = np.interp(n - sway * RATE, n, y)
        times = times + np.interp(times, n / RATE, sway)
    return y, times


class Beats(unittest.TestCase):
    def test_eighth_notes_are_not_counted_as_beats(self):
        self.assertAlmostEqual(track(drums(83.0, 60)[0]).tempo, 83.0, delta=0.3)
        self.assertAlmostEqual(track(drums(95.0, 60)[0]).tempo, 95.0, delta=0.3)

    def check(self, y, real, tolerance=0.035):
        pulse = track(y)
        self.assertIsNotNone(pulse)
        found = pulse.beats[(pulse.beats >= real[0] - 0.1) & (pulse.beats <= real[-1] + 0.1)]
        self.assertEqual(len(found), len(real))                       # none lost, none added
        self.assertLess(np.abs(found - real).max(), tolerance)
        return pulse

    def test_tempo_is_exact(self):
        for tempo in (87.0, 110.0, 133.0, 147.0):
            with self.subTest(tempo=tempo):
                y, real = drums(tempo, 40)
                self.assertAlmostEqual(self.check(y, real).tempo, tempo, delta=0.3)

    def test_no_beat_is_lost_in_a_quiet_part(self):
        y, real = drums(120.0, 60, quiet=(20.0, 36.0))
        self.check(y, real)

    def test_a_break_without_any_sound_is_bridged(self):
        y, real = drums(133.0, 60)
        y[int(25 * RATE):int(33 * RATE)] = 0.0
        self.check(y, real)

    def test_a_slowly_drifting_tempo_is_followed(self):
        y, real = drums(lambda n: 120.0 + 1.5 * np.sin(n / 25), 60)
        self.check(y, real, tolerance=0.05)

    def test_accents_between_the_beats_do_not_move_the_beat(self):
        """The tracker used to slip half a beat where the chords come early, and the drums of the new band were then written on the wrong beats."""
        y, real = pushed(156.0, 70, (22, 46))
        self.check(y, real)

    def test_one_phase_leaves_a_free_tempo_alone(self):
        n = np.arange(200)
        comb, low, half = np.ones((200, beats.STEPS)), np.ones((200, beats.STEPS)), beats.STEPS // 2
        comb[:, [0, half]] = 3.0                                                                                      # something is struck on the beat and between
        slip = np.where((n > 60) & (n < 120), half, 0)
        for shift in (n * 0, np.round(8 * np.sin(n / 12)).astype(int), np.where(slip > 0, beats.STEPS // 3, 0),       # steady, breathing, moved by a third of a beat and back,
                      np.where(n < 140, 0, half), np.where(slip > 0, beats.STEPS, 0)):                                # moved once for good (which side is right?), and by whole beats
            self.assertIsNone(beats.one_phase(shift, comb, low))
        self.assertEqual(set(beats.one_phase(slip, comb, low) % beats.STEPS), {0})                                    # the longer part decides
        low[:, half] = 40.0                                                                                           # unless the bass says otherwise
        self.assertEqual(set(beats.one_phase(slip, comb, low) % beats.STEPS), {half})

    def test_a_machine_keeps_time_where_only_the_offbeats_are_heard(self):
        """The tracker followed the synth of a dance track and came back late. Every chorus was then read a sixteenth late, and the words began on the weak sixteenths."""
        for late in (0.25, 0.5, 0.75):
            y, real = club(128.0, 100, (30, 62), late)
            with self.subTest(late=late):
                pulse = self.check(y, real)
                self.assertAlmostEqual(pulse.tempo, 128.0, delta=0.02)
                self.assertLess(np.ptp(np.diff(pulse.beats)), 0.001)                                                  # one straight line from the first beat to the last
        with mock.patch.object(beats, "strict", return_value=None):
            wandering = track(club(128.0, 100, (30, 62), 0.25)[0]).beats
        self.assertGreater(max(np.abs(real - wandering[np.abs(wandering - real).argmin()]) for real in club(128.0, 100, (30, 62))[1]), 0.08)      # without it, the beat is lost

    def test_a_player_is_not_pressed_into_a_straight_line(self):
        y, real = club(128.0, 100, (30, 62), 0.5, human=0.025)
        with mock.patch.object(beats, "strict", return_value=None):
            before = track(y).beats
        np.testing.assert_array_equal(track(y).beats, before)

    def test_only_a_shuffle_swings(self):
        for offbeat, swung in ((0.5, False), (2 / 3, True), (0.75, False)):
            y, _ = drums(118.0, 40, offbeat=offbeat)
            self.assertEqual(beats.swings(y, track(y).beats), swung, offbeat)

    def test_nothing_to_find(self):
        self.assertIsNone(track(np.zeros(RATE * 10)))
        self.assertIsNone(track(np.random.default_rng(0).normal(size=RATE * 2)))        # too short
        self.assertIsNone(beats.tempo_of(np.random.default_rng(0).normal(size=RATE * 30) * 0.1))


class SmoothedTest(unittest.TestCase):
    """The transcription writes its beats on a 20 ms grid. Smoothing takes the grid out, and keeps a change of tempo where it is."""

    def test_the_grid_goes_away_and_a_tempo_change_stays_sharp(self) -> None:
        steps = np.r_[np.full(60, 60 / 137.3), np.full(60, 60 / 119.6)]
        real = np.r_[0.31, 0.31 + np.cumsum(steps)]
        written = np.round(real / 0.02) * 0.02
        self.assertGreater(np.abs(written - real).max(), 0.009)
        out = smoothed(written)
        self.assertLess(np.abs(out - real).max(), np.abs(written - real).max())
        self.assertLess(np.sqrt(np.mean((out - real) ** 2)), 0.6 * np.sqrt(np.mean((written - real) ** 2)))
        self.assertTrue((np.diff(out) > 0.4).all())

    def test_a_short_list_stays_as_it_is(self) -> None:
        self.assertEqual(list(smoothed([0.0, 0.5, 1.0])), [0.0, 0.5, 1.0])


if __name__ == "__main__":
    unittest.main()
