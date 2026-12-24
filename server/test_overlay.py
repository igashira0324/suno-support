"""Tests for music_key.py, resing.py and the 歌付与 endpoints (no GPU, no model, no server).

Run: server/venv/Scripts/python.exe server/test_overlay.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import music_key as mk  # noqa: E402
import resing  # noqa: E402
from overlay_sections import plan_on_map  # noqa: E402

FT = 512 / 22050
MAJOR, MINOR = (0, 4, 7), (0, 3, 7)


def chroma_of(progression, seconds_per_chord: float = 2.0, seed: int = 0) -> np.ndarray:
    """A clean chroma of a chord list [(root, triad)], with a little noise."""
    rng = np.random.default_rng(seed)
    columns = []
    for root, triad in progression:
        one = np.full(12, 0.08)
        one[[(root + t) % 12 for t in triad]] = 1.0
        columns.append(np.repeat(one[:, None], int(round(seconds_per_chord / FT)), axis=1))
    c = np.concatenate(columns, axis=1)
    return np.clip(c + rng.normal(0, 0.03, c.shape), 0, None)


def loop(tonic: int, times: int):
    """I - V - vi - IV in a major key."""
    return [(tonic, MAJOR), ((tonic + 7) % 12, MAJOR), ((tonic + 9) % 12, MINOR), ((tonic + 5) % 12, MAJOR)] * times


class KeyTest(unittest.TestCase):
    def test_one_key(self) -> None:
        regions = mk.key_regions(chroma_of(loop(7, 8)), FT)
        self.assertEqual([r.family for r in regions], [7])
        self.assertEqual(regions[0].scale, frozenset({7, 9, 11, 0, 2, 4, 6}))

    def test_half_step_up_for_the_last_chorus(self) -> None:
        beats = np.arange(0, 96, 0.5)
        regions = mk.key_regions(chroma_of(loop(7, 8) + loop(8, 4)), FT, beats)       # G for 64 s, then A flat
        self.assertEqual([r.family for r in regions], [7, 8])
        self.assertAlmostEqual(regions[1].start, 64.0, delta=1.0)
        self.assertIn(round(regions[1].start, 3), {round(b, 3) for b in beats})
        self.assertEqual(mk.steps_between(*regions), 1)
        self.assertEqual(mk.region_at(regions, 10).family, 7)
        self.assertEqual(mk.region_at(regions, 1e9).family, 8)
        self.assertEqual(mk.region_between(regions, 50, 90).family, 8)

    def test_a_borrowed_chord_is_not_a_key_change(self) -> None:
        song = loop(0, 4) + [(5, MINOR), (10, MAJOR)] + loop(0, 4)
        self.assertEqual([r.family for r in mk.key_regions(chroma_of(song), FT)], [0])

    def test_a_verse_around_the_dominant_is_not_in_the_key_next_door(self) -> None:
        """G and D major share six of their seven notes: only the C tells them apart, however often D is heard."""
        verse = [(2, MAJOR), (7, MAJOR), (2, MAJOR), (9, MINOR)] * 4                   # V - I - V - ii, 32 seconds
        self.assertEqual([r.family for r in mk.key_regions(chroma_of(loop(7, 4) + verse + loop(7, 4)), FT)], [7])

    def test_names_are_spelled_as_musicians_do_and_can_be_read_back(self) -> None:
        self.assertEqual(mk.KeyRegion(0, 1, 8, "major").name, "Ab major")             # not "G# major"
        self.assertEqual(mk.KeyRegion(0, 1, 5, "minor").name, "F minor")
        self.assertEqual(mk.KeyRegion(0, 1, 6, "minor").name, "F# minor")
        for tonic in range(12):
            for mode in ("major", "minor"):
                self.assertEqual(mk.read_key(mk.KeyRegion(0, 1, tonic, mode).name), (tonic, mode))
        self.assertEqual(mk.read_key("A♭ major"), (8, "major"))
        self.assertIsNone(mk.read_key("unknown"))
        self.assertIsNone(mk.read_key(None))

    def test_steps_are_the_short_way(self) -> None:
        def key(tonic, mode="major"):
            return mk.KeyRegion(0, 1, tonic, mode)
        self.assertEqual(mk.steps_between(key(11), key(0)), 1)
        self.assertEqual(mk.steps_between(key(0), key(11)), -1)
        self.assertEqual(mk.steps_between(key(4, "minor"), key(7)), 0)                # E minor and G major share a scale

    def test_silence(self) -> None:
        self.assertEqual(len(mk.key_regions(np.zeros((12, 500)), FT)), 1)


class MelodyTest(unittest.TestCase):
    def test_scale_and_range(self) -> None:
        g_major = {7, 9, 11, 0, 2, 4, 6}
        self.assertEqual(resing.to_scale(65.4, g_major), 66)
        self.assertEqual(resing.to_scale(64.4, g_major), 64)
        self.assertEqual([resing.fold(p, 60, 74) for p in (47, 60, 74, 75, 90)], [71, 60, 74, 63, 66])

    def test_beats_reach_both_ends(self) -> None:
        ext = resing.extend_beats(np.arange(10.0, 90.0, 0.5), 100.0)
        self.assertLess(ext[0], 0.0)
        self.assertGreater(ext[-1], 100.0)
        self.assertTrue(np.allclose(np.diff(ext), 0.5))

    def test_a_repeat_is_found_although_the_section_edges_are_off(self) -> None:
        a, b = loop(0, 2), [(2, MINOR), (7, MAJOR), (0, MAJOR), (9, MINOR)] * 2
        song = a + b + a + b + a                                                        # 2 s per chord, 16 s per part
        ext = resing.extend_beats(np.arange(0, 80, 0.5), 80.0)
        lags = resing.repeat_lags(chroma_of(song), ext, 16.0, 32.0, nominal=30.5, step=0)  # really 32 s = 64 beats
        self.assertEqual(lags[0][1], 64)
        up = chroma_of(a + b + a + [((r + 1) % 12, t) for r, t in b])
        self.assertEqual(resing.repeat_lags(up, ext, 16.0, 32.0, nominal=33.0, step=1)[0][1], 64)

    def test_detected_notes_are_kept_until_the_stem_changes(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            stem = Path(d) / "take.wav"
            stem.write_bytes(b"1")
            with mock.patch("librosa.load", return_value=(np.zeros(10), 22050)), \
                    mock.patch.object(resing, "segment_notes", return_value=[resing.Note(0.1, 0.5, 64.2)]) as seg:
                first = resing.notes_of_take(stem)
                self.assertEqual(resing.notes_of_take(stem), first)
                self.assertEqual(seg.call_count, 1)
                stem.write_bytes(b"22")
                resing.notes_of_take(stem)
                self.assertEqual(seg.call_count, 2)


class OldRecordTest(unittest.TestCase):
    def test_a_run_stored_without_its_length_can_be_sung_again(self) -> None:
        import wave
        with tempfile.TemporaryDirectory() as d:
            track = Path(d) / "track.wav"
            with wave.open(str(track), "wb") as w:
                w.setparams((1, 2, 8000, 0, "NONE", ""))
                w.writeframes(b"\0\0" * 20000)                          # 2.5 s
            (Path(d) / "overlay.json").write_text(
                json.dumps({"instrumental_path": str(track), "takes": [], "result": {}}), encoding="utf-8")
            seen = []

            def build(meta, voice, **options):
                seen.append(meta["duration"])
                raise resing.ResingError("ここまで")
            with mock.patch.dict(resing.JOBS, {"ov_x": {}}, clear=True), mock.patch.object(resing, "build_score", build):
                resing.run("ov_x", Path(d), None, voice_name="v", range_low=60, range_high=74, expressiveness=1.0)
                self.assertEqual(resing.JOBS["ov_x"]["error"], "ここまで")
            self.assertAlmostEqual(seen[0], 2.5, places=2)


class OutdatedTest(unittest.TestCase):
    def test_reasons(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            meta = {"takes": [{"section": 1, "take": 1, "selected": True}, {"section": 1, "take": 2}]}
            (out / "overlay.json").write_text(json.dumps(meta), encoding="utf-8")
            result = {"engine": resing.ENGINE_VERSION, "source_takes": resing.taken(meta)}
            self.assertIsNone(resing.outdated(result, out))
            self.assertEqual(resing.outdated({}, out), "engine")
            meta["takes"][0]["selected"], meta["takes"][1]["selected"] = False, True
            (out / "overlay.json").write_text(json.dumps(meta), encoding="utf-8")
            self.assertEqual(resing.outdated(result, out), "takes")
            (out / "resing").mkdir()
            (out / "resing" / "result.json").write_text(json.dumps(result), encoding="utf-8")
            with mock.patch.dict(resing.JOBS, {}, clear=True):
                self.assertEqual(resing.status("ov_x", out)["outdated"], "takes")
                self.assertEqual(resing.status("ov_y", out / "none"), {"status": "none"})


class EndpointTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from fastapi import BackgroundTasks, HTTPException
        from routers import acestep
        cls.api, cls.HTTPException, cls.BackgroundTasks = acestep, HTTPException, BackgroundTasks

    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        patcher = mock.patch.object(self.api, "OVERLAY_DIR", Path(self.dir.name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def store(self, task_id: str, **extra) -> None:
        folder = Path(self.dir.name) / task_id
        folder.mkdir()
        meta = {"duration": 100.0, "takes": [], "result": {"lyrics_original": "[Verse]\n一行目\n二行目", "sections": [{}, {}],
                                                           "matched_lines": 1, "total_lines": 2}, **extra}
        (folder / "overlay.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")

    def refused(self, status: int, call, *args) -> str:
        with self.assertRaises(self.HTTPException) as caught:
            call(*args)
        self.assertEqual(caught.exception.status_code, status)
        return caught.exception.detail

    def test_finished_runs_are_listed_and_can_be_opened(self) -> None:
        self.store("ov_00000001", created=100, source_name="曲.wav")
        self.store("ov_00000002", created=200)
        (Path(self.dir.name) / "ov_00000003").mkdir()                                   # still running, or failed
        (Path(self.dir.name) / "ov_00000004").mkdir()
        (Path(self.dir.name) / "ov_00000004" / "overlay.json").write_text("{broken", encoding="utf-8")
        runs = self.api.acestep_overlay_list()["runs"]
        self.assertEqual([r["task_id"] for r in runs], ["ov_00000002", "ov_00000001"])
        self.assertEqual((runs[1]["source_name"], runs[1]["first_line"], runs[1]["resung"]), ("曲.wav", "一行目", False))
        one = self.api.acestep_overlay_result("ov_00000001")
        self.assertEqual((one["status"], one["result"]["total_lines"]), ("completed", 2))
        self.refused(404, self.api.acestep_overlay_result, "ov_00000003")
        self.refused(404, self.api.acestep_overlay_result, "../ov_00000001")

    def test_the_plan_is_shown_before_the_long_run(self) -> None:
        song = Path(self.dir.name) / "song.wav"
        song.write_bytes(b"x")
        ask = lambda lyrics, path=song: self.api.OverlayPlanRequest(instrumental_url=str(path), lyrics=lyrics)  # noqa: E731
        with mock.patch("song_map.analyze_file", return_value=None), mock.patch.object(self.api.librosa, "get_duration", return_value=60.0):
            plan = self.api.acestep_overlay_plan(ask("[Verse 1]\nさくら\n[Chorus @0:30]\nはなび"))
            self.refused(400, self.api.acestep_overlay_plan, ask("[Intro]"))
        self.assertEqual((plan["placement"], plan["bpm"], plan["duration"]), ("lyrics", None, 60.0))
        self.assertEqual([(s["label"], s["start"], s["row"]) for s in plan["sections"]], [("Verse 1", 0.0, 0), ("Chorus", 30.0, 2)])
        self.refused(404, self.api.acestep_overlay_plan, ask("歌", Path(self.dir.name) / "none.wav"))
        self.refused(404, self.api.acestep_overlay_plan, ask("歌", Path(self.dir.name)))
        with mock.patch("song_map.analyze_file", side_effect=RuntimeError("not audio")):
            self.assertIn("not audio", self.refused(400, self.api.acestep_overlay_plan, ask("歌")))

    def test_adding_vocals_needs_the_base_model(self) -> None:
        song = Path(self.dir.name) / "song.wav"
        song.write_bytes(b"x")
        request = self.api.VocalOverlayRequest(instrumental_url=str(song), lyrics="歌", prompt="pop")
        queue = self.BackgroundTasks()
        with mock.patch.object(self.api.acestep_service, "loaded_models", return_value=["acestep-v15-turbo"]):
            self.assertIn("run_base.bat", self.refused(409, self.api.acestep_generate_vocals_overlay, request, queue))
        for loaded in (["acestep-v15-base"], None):                                    # None: could not be asked
            with mock.patch.object(self.api.acestep_service, "loaded_models", return_value=loaded):
                task_id = self.api.acestep_generate_vocals_overlay(request, queue)["task_id"]
                self.assertEqual(self.api.tasks.pop(task_id)["type"], "vocal_overlay")
        self.assertEqual(len(queue.tasks), 2)

    def test_generation_is_refused_while_another_job_has_the_gpu(self) -> None:
        request = self.api.AceStepRequest(prompt="pop")
        folder = mock.patch.object(self.api, "ACESTEP_LOCAL_DIR", Path(self.dir.name))
        with folder, mock.patch.object(self.api.acestep_service, "release_task", return_value={"data": {"task_id": "t"}}) as release:
            with mock.patch.object(self.api.gpu_slot, "_holder", "yue2gen_1"):
                self.assertIn("GPU", self.refused(409, self.api.acestep_generate, request))
            release.assert_not_called()
            self.assertEqual(self.api.acestep_generate(request)["task_id"], "t")

    def test_the_given_track_is_laid_over_the_accompaniment_made_for_it(self) -> None:
        import shutil
        import soundfile as sf
        base, t = Path(self.dir.name), np.arange(2 * 44100) / 44100
        voice, band = 0.2 * np.sin(2 * np.pi * 440 * t), np.random.default_rng(0).normal(0, 0.05, (len(t), 2))
        sf.write(base / "voice.wav", voice, 44100)
        run = base / "run-1"
        run.mkdir()
        (run / "generated_0.mp3").write_bytes(b"x")
        (run / "request.json").write_text(json.dumps({"task_type": "complete", "source": str(base / "voice.wav")}), encoding="utf-8")

        def split(path, out):
            sf.write(out / "instrumental.wav", band, 44100)
            return mock.Mock(instrumental_path=out / "instrumental.wav")
        with mock.patch.multiple(self.api, ACESTEP_LOCAL_DIR=base, split_song=split,
                                 transcode_to_mp3=lambda p: Path(shutil.copy(p, p.with_suffix(".mp3")))):
            queue = self.BackgroundTasks()
            self.assertEqual([f["label"] for f in self.api.acestep_generated_list()["runs"][0]["files"]], ["Generated Audio"])
            job = self.api.acestep_with_source("run-1", queue)["task_id"]
            self.api.run_with_source_task(job, run, base / "voice.wav")
            files = self.api.tasks.pop(job)["result"]["files"]
            self.assertEqual([f["url"].rsplit("/", 1)[1] for f in files], ["with_source_0.mp3", "generated_0.mp3"])
            self.assertEqual(self.api.acestep_generated_list()["runs"][0]["files"], files)
            for other in ("run-2", "../run-1"):
                self.refused(404, self.api.acestep_with_source, other, queue)
        self.assertEqual(sorted(p.name for p in run.iterdir()), ["generated_0.mp3", "request.json", "with_source_0.mp3"])
        shutil.copy(run / "with_source_0.mp3", base / "mix.wav")                         # the "MP3" of this test is a WAV
        mixed, _ = sf.read(base / "mix.wav")
        self.assertGreater(float(np.corrcoef(mixed.mean(1), voice)[0, 1]), 0.7)

    def test_mix_keeps_the_instrumental_as_it_is(self) -> None:
        import soundfile as sf
        rng = np.random.default_rng(0)
        folder = Path(self.dir.name)
        inst = (rng.normal(0, 0.05, (48000, 2))).astype(np.float32)
        sf.write(folder / "inst.wav", inst, 48000, subtype="FLOAT")
        sf.write(folder / "vocal.wav", np.zeros((22050, 1), dtype=np.float32), 44100, subtype="FLOAT")
        with mock.patch.object(self.api, "transcode_to_mp3", side_effect=lambda p: p):
            for level in (3.0, None):
                out = self.api._mix_overlay(folder / "vocal.wav", folder / "inst.wav", folder / "mix", master=False, level_db=level)
                mixed, sr = sf.read(out, dtype="float32")
                self.assertEqual((sr, len(mixed)), (48000, 48000))                      # was brought down to 44.1 kHz
                self.assertLess(float(np.abs(mixed - inst).max()), 1e-6)
        self.assertEqual([p.name for p in (folder / "mix").iterdir()], ["merged_output.wav"])

    def test_voice_lies_above_the_instrumental_whatever_its_own_level(self) -> None:
        import soundfile as sf
        rng, folder, t = np.random.default_rng(0), Path(self.dir.name), np.arange(4 * 44100) / 44100
        inst = rng.normal(0, 0.05, (len(t), 2)).astype(np.float32)
        voice = np.sin(2 * np.pi * 300 * t) * (t % 1.0 < 0.8)
        sf.write(folder / "inst.wav", inst, 44100, subtype="FLOAT")
        seen = []
        for name, size in (("faint", 0.01), ("loud", 0.4)):
            sf.write(folder / f"{name}.wav", (voice * size).astype(np.float32), 44100, subtype="FLOAT")
            with mock.patch.object(self.api, "transcode_to_mp3", side_effect=lambda p: p):
                out = self.api._mix_overlay(folder / f"{name}.wav", folder / "inst.wav", folder / name, master=False, level_db=3.0)
            mixed, _ = sf.read(out, dtype="float32")
            gain = float((mixed * inst).sum() / (inst ** 2).sum())
            on = t % 1.0 < 0.8
            seen.append(10 * np.log10(float(((mixed - gain * inst)[on].mean(1) ** 2).mean() / ((gain * inst)[on].mean(1) ** 2).mean())))
        self.assertAlmostEqual(seen[0], seen[1], delta=0.5)
        self.assertAlmostEqual(seen[0], 3.0, delta=1.5)

    def test_only_a_cover_may_let_go_of_its_source(self) -> None:
        sent = {}
        with mock.patch.object(self.api.acestep_service.requests, "post") as post:
            for task in ("cover", "repaint", "complete", "lego"):
                self.api.acestep_service.release_task("pop", "la", task_type=task, src_audio_path="x.wav", audio_cover_strength=0.8)
                sent[task] = post.call_args.kwargs["json"]["audio_cover_strength"]
        self.assertEqual(sent, {"cover": 0.8, "repaint": 1.0, "complete": 1.0, "lego": 1.0})

    def test_loaded_models_are_read_from_either_answer(self) -> None:
        service = self.api.acestep_service
        for answer, models in (({"object": "list", "data": [{"id": "acestep/acestep-v15-turbo", "name": "ACE-Step acestep-v15-turbo"}]}, ["acestep-v15-turbo"]),
                               ({"data": {"models": [{"name": "acestep-v15-base", "is_default": True}]}}, ["acestep-v15-base"]),
                               ({"object": "list", "data": []}, [])):
            with mock.patch.object(service.requests, "get") as get:
                get.return_value.json.return_value = answer
                self.assertEqual(service.loaded_models(), models)
        with mock.patch.object(service.requests, "get", side_effect=OSError):
            self.assertIsNone(service.loaded_models())

    def takes_made(self, sections: int, score: float, seconds: float = 18.0) -> list:
        import overlay_sections as ov
        import take_scoring
        folder = Path(self.dir.name)
        plans = [ov.SectionPlan(i, (seconds + 2) * i, (seconds + 2) * i + seconds, "[Chorus]\nla", 4, "Chorus") for i in range(sections)]
        self.asked = []

        def generate(task_id, source, prompt, lyrics, seed, kwargs, timeout, on_progress):
            self.asked.append((lyrics.count("la"), kwargs["audio_duration"]))
            return folder / "raw.wav"

        def scored(task_id, item, stem_dir, lyrics, language, warnings, lead_in_seconds=0.0):
            return {"take": item["take"], "seed": item["seed"], "separator": "x", "vocal_path": str(folder / f"{item['take']}.wav"), "vocal_url": "",
                    "score": score, "lyric_coverage": score, "flags": [], "matched_lines": 2, "total_lines": 4}
        request = self.api.VocalOverlayRequest(instrumental_url="x")
        with mock.patch.dict(self.api.tasks, {"t": {"status": "processing"}}), \
                mock.patch.multiple(self.api, _generate_lego_take=generate, _score_generated=scored, _unload_whisper=lambda: None), \
                mock.patch.multiple(ov, cut_section_audio=lambda *a: [folder] * sections, cut_window=lambda *a: None,
                                    voice_embedding=lambda p: None, assemble_stem=lambda *a: folder / "a.wav"), \
                mock.patch.object(take_scoring, "measure_in_key", lambda *a: None):
            out = self.api._overlay_sections("t", plans, folder, "", "ja", {}, 10, request, 1, folder, [], 100.0, lambda s: s)
        return [s["takes_generated"] for s in out["sections"]]

    def test_more_takes_are_made_while_the_words_are_missing(self) -> None:
        self.assertEqual(self.takes_made(1, 0.6), [16])                            # stopped after 4
        self.assertEqual(self.takes_made(2, 0.6), [16, 16])
        self.assertEqual(self.takes_made(1, 0.9), [4])

    def test_a_section_is_sung_on_from_the_one_before_it(self) -> None:
        self.takes_made(2, 0.6, seconds=18.0)                                      # too short to be sung alone
        self.assertEqual(self.asked[:8], [(1, 18.0)] * 4 + [(2, 38.0)] * 4)
        self.assertEqual(set(self.asked[8:]), {(1, 18.0), (2, 38.0)})
        self.takes_made(2, 0.6, seconds=30.0)                                      # alone first, then after the one before it
        self.assertEqual(self.asked[:8], [(1, 30.0)] * 8)
        self.assertEqual([a for a in self.asked[8:] if a[0] == 2], [(2, 62.0)] * 12)
        self.takes_made(2, 0.6, seconds=45.0)                                      # together they would be too long for the GPU
        self.assertEqual(set(self.asked), {(1, 45.0)})

    def test_of_two_equal_takes_the_one_without_other_words_wins(self) -> None:
        def take(number, score, **more):
            return {"section": 1, "take": number, "score": score, "flags": [], **more}
        pick = lambda *takes: self.api._select_section_takes(list(takes), 1)[0]["take"]   # noqa: E731
        self.assertEqual(pick(take(1, 0.90, extra_words=1.2), take(2, 0.88, extra_words=0.1)), 2)
        self.assertEqual(pick(take(1, 0.90, extra_words=0.2), take(2, 0.88, extra_words=0.0)), 1)      # a few are normal
        self.assertEqual(pick(take(1, 0.90, extra_words=5.0), take(2, 0.70)), 1)                        # the lyrics count more
        self.assertEqual(pick(take(1, 0.90, extra_words=None), take(2, 0.88, extra_words=0.0)), 1)     # stored by an older version

    def test_words_that_are_not_in_the_lyrics_are_counted(self) -> None:
        import take_scoring
        from vocal_align import Word
        heard = [Word("さくらさくら", 0.0, 2.0, "さくらさくら"), Word("らららららら", 2.0, 4.0, "らららららら")]
        with mock.patch("vocal_align.whisper_words_cached", return_value=heard):
            seen = take_scoring.measure_lyrics(Path("x.wav"), "[Verse]\nさくらさくら", "ja")
        self.assertEqual((seen["lyric_coverage"], seen["extra_words"]), (1.0, 1.0))

    def test_english_lines_heard_as_katakana_are_not_extra_words(self) -> None:
        import take_scoring
        from vocal_align import Word
        words = [Word("さくらさくら", 0.0, 2.0, "さくらさくら"), Word("ステイウィズミー", 2.0, 4.0, "すていうぃずみー")]
        with mock.patch("vocal_align.whisper_words_cached", return_value=words):
            seen = take_scoring.measure_lyrics(Path("x.wav"), "[Verse]\nさくらさくら\nStay with me", "ja")
        self.assertEqual((seen["lyric_coverage"], seen["extra_words"]), (1.0, 0.0))

    def test_a_start_time_before_another_tag(self) -> None:
        from overlay_sections import _blocks
        block = _blocks("[Verse 1 @0:15][female vocal]\nさくら")[0]
        self.assertEqual((block["time"], block["label"], block["tag"]), (15.0, "Verse 1", "[Verse 1][female vocal]"))


class PlacedOnTheSong(unittest.TestCase):
    """plan_on_map: the lyric sections go to the song's own verses and choruses."""
    FORM = [("intro", 4, -18.0), ("verse", 8, -6.0), ("chorus", 16, 0.0), ("break", 4, -8.0),
            ("verse", 8, -6.0), ("chorus", 16, 0.0), ("outro", 4, -9.0)]
    BAR = 2.0                                                                    # 120 BPM
    LYRICS = """[Intro]
[Verse 1]
あいうえおかきくけこ
さしすせそたちつてと
なにぬねのはひふへほ
まみむめもやゆよらり
[Chorus]
あかさたなはまや
いきしちにひみり
うくすつぬふむゆ
えけせてねへめれ
[Verse 2]
あいうえおかきくけこ
さしすせそたちつてと
なにぬねのはひふへほ
まみむめもやゆよらり
[Chorus]
あかさたなはまや
いきしちにひみり
うくすつぬふむゆ
えけせてねへめれ"""

    def song(self, confidence: float = 1.0):
        from music_key import KeyRegion
        from song_map import BEATS, Bar, SongMap
        kinds = [(kind, k) for kind, bars, _ in self.FORM for k in range(bars)]
        levels = [level for _, bars, level in self.FORM for _ in range(bars)]
        n, key = len(kinds), KeyRegion(0.0, len(kinds) * self.BAR, 7, "major")
        bars = [Bar(k * self.BAR, (k + 1) * self.BAR, ("G", "G"), key, levels[k], 1.0 if kinds[k][1] == 0 else 0.0) for k in range(n)]
        alike = np.array([[1.0 if a[0] == b[0] and a[1] % 8 == b[1] % 8 else 0.0 for b in kinds] for a in kinds])
        return SongMap(n * self.BAR, 120.0, np.arange(n * BEATS + 1) * self.BAR / BEATS, np.arange(n + 1) * BEATS, bars, [key], alike, confidence)

    def test_sections_start_where_the_music_does(self):
        plans = plan_on_map(self.LYRICS, self.song())
        self.assertEqual([p.label for p in plans], ["Verse 1", "Chorus", "Verse 2", "Chorus"])
        for plan, bar in zip(plans, (4, 12, 32, 40)):
            self.assertLessEqual(abs(plan.start - bar * self.BAR), self.BAR)     # up to one bar of lead-in
        for a, b in zip(plans, plans[1:]):
            self.assertLessEqual(a.end, b.start)
        self.assertGreaterEqual(plans[2].start - plans[1].end, 2 * self.BAR)      # nobody sings over the break

    def test_a_long_chorus_gets_its_lyrics_twice(self):
        plans = plan_on_map(self.LYRICS, self.song())
        self.assertEqual([p.n_lines for p in plans], [4, 8, 4, 8])
        self.assertEqual(plans[1].lyrics.count("あかさたなはまや"), 2)
        self.assertEqual([p.n_lines for p in plan_on_map(self.LYRICS, self.song(), repeat_chorus=False)], [4, 4, 4, 4])

    def test_an_empty_tag_leaves_room_before_the_next_section(self):
        from overlay_sections import _blocks, lyric_blocks
        told = self.LYRICS.replace("[Verse 2]", "[Interlude]\n[Verse 2]")
        self.assertEqual([b.after_rest for b in lyric_blocks(_blocks(told))], [True, False, True, False])
        self.assertEqual([b.after_rest for b in lyric_blocks(_blocks(self.LYRICS))], [True, False, False, False])
        plans = plan_on_map(told, self.song())
        self.assertEqual([p.label for p in plans], ["Verse 1", "Chorus", "Verse 2", "Chorus"])
        self.assertGreaterEqual(plans[2].start - plans[1].end, 2 * self.BAR)      # 4 bars, less the tail and the lead-in

    def starts(self, lyrics: str):
        from overlay_sections import preview
        shown = preview(lyrics, self.song(), 120.0)
        self.assertEqual(shown["placement"], "map")
        return [b["start"] / self.BAR for b in shown["sections"]]

    def test_a_given_time_moves_that_section_only(self):
        self.assertEqual(self.starts(self.LYRICS), [4, 12, 32, 40])
        self.assertEqual(self.starts(self.LYRICS.replace("[Verse 2]", "[Verse 2 @0:56.7]")), [4, 12, 28, 40])   # the nearest bar
        self.assertEqual(self.starts(self.LYRICS.replace("[Chorus]", "[Chorus @0:28]", 1)), [4, 14, 32, 40])     # although nothing begins there

    def test_a_time_out_of_order_is_reported_and_not_used(self):
        from overlay_sections import preview
        rows = preview(self.LYRICS.replace("[Chorus]", "[Chorus @0:50]", 1).replace("[Verse 2]", "[Verse 2 @0:30]"), self.song(), 120.0)["sections"]
        self.assertEqual([(r["timed"], r["ignored"]) for r in rows], [(False, False), (True, False), (False, True), (False, False)])
        self.assertEqual(rows[1]["start"], 50.0)

    def test_nobody_sings_after_the_time_of_an_interlude(self):
        told = self.LYRICS.replace("[Verse 2]", "[Interlude @0:40]\n[Verse 2]")
        from overlay_sections import preview
        rows = preview(told, self.song(), 120.0)["sections"]
        self.assertLessEqual(rows[1]["end"], 40.0)
        self.assertGreaterEqual(rows[2]["start"], 40.0)

    def test_the_preview_says_where_each_tag_is_in_the_lyrics(self):
        from overlay_sections import preview
        rows = preview(self.LYRICS, self.song(), 120.0)["sections"]
        lines = self.LYRICS.split("\n")
        self.assertEqual([lines[r["row"]] for r in rows], ["[Verse 1]", "[Chorus]", "[Verse 2]", "[Chorus]"])
        self.assertEqual([(r["n_lines"], r["times"], r["first_line"]) for r in rows[:2]], [(4, 1, "あいうえおかきくけこ"), (4, 2, "あかさたなはまや")])
        guessed = preview("あいうえお\n[Chorus @1:00]\nかきくけこ", None, 120.0)
        self.assertEqual((guessed["placement"], [(r["row"], r["start"], r["timed"]) for r in guessed["sections"]]),
                         ("lyrics", [(None, 0.0, False), (1, 60.0, True)]))

    def test_long_sections_are_cut_at_a_bar(self):
        plans = plan_on_map(self.LYRICS, self.song(), max_len=20.0)
        self.assertEqual(sum(p.n_lines for p in plans), 24)
        for a, b in zip(plans, plans[1:]):
            if a.end == b.start:
                self.assertAlmostEqual(a.end % self.BAR, 0.0)

    def test_a_short_section_gets_room_where_nobody_sings(self):
        plans = plan_on_map(self.LYRICS + "\n[Outro]\nあかさたな", self.song(), max_len=33.0)   # too long to join the chorus
        self.assertEqual(plans[-1].label, "Outro")
        self.assertAlmostEqual(plans[-1].end, 56 * self.BAR + 8.0)                # the 4 bars after the chorus: all there is
        self.assertLessEqual(plans[-2].end, plans[-1].start)

    def test_an_interlude_is_not_swallowed_by_joining_short_sections(self):
        from overlay_sections import _merge_short
        verse = {"tag": "[Verse 2]", "label": "Verse 2", "lines": ["あ", "い"], "start": 34.0, "end": 41.0}
        chorus = {"tag": "[Chorus]", "label": "Chorus", "lines": ["う"], "start": 55.0, "end": 70.0}
        self.assertEqual([b["label"] for b in _merge_short([verse, chorus], 12.0, 40.0, max_gap=2.0)], ["Verse 2", "Chorus"])
        self.assertEqual(len(_merge_short([verse, dict(chorus, start=42.0)], 12.0, 40.0, max_gap=2.0)), 1)

    def test_it_steps_back_when_it_cannot_tell(self):
        self.assertEqual(plan_on_map(self.LYRICS, self.song(confidence=0.0)), [])
        self.assertEqual(plan_on_map("[Intro]", self.song()), [])


if __name__ == "__main__":
    unittest.main()
