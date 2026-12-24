"""Tests for separation.split_song (no GPU, no model: a fake Separator writes the stems).

Run: server/venv/Scripts/python.exe server/test_separation.py
"""

from __future__ import annotations

import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))

import separation  # noqa: E402

SR = 8000
separation._release_cuda = lambda: None      # torch is not needed here


def fake_library(stems: dict, broken: tuple = ()):
    """audio_separator.separator with a Separator that writes the given stems (name -> level)."""
    class Separator:
        def __init__(self, output_dir, output_single_stem=None, **_):
            self.dir, self.only = Path(output_dir), output_single_stem

        def load_model(self, model_filename):
            if model_filename in broken:
                raise RuntimeError("no such model")
            self.model = Path(model_filename).stem

        def separate(self, path):
            names = []
            for stem, level in stems.items():
                if self.only and stem != self.only:
                    continue
                names.append(f"{Path(path).stem}_({stem})_{self.model}.wav")
                sf.write(str(self.dir / names[-1]), np.full((SR, 2), level, np.float32), SR)
            return names[::-1]

    module = types.ModuleType("audio_separator.separator")
    module.Separator = Separator
    return mock.patch.dict(sys.modules, {"audio_separator": types.ModuleType("audio_separator"), "audio_separator.separator": module})


class SplitSongTest(unittest.TestCase):
    def split(self, stems, name="song.wav", broken=()):
        with tempfile.TemporaryDirectory() as tmp, fake_library(stems, broken):
            out = Path(tmp) / "out"
            result = separation.split_song(Path(tmp) / name, out)
            levels = [round(float(sf.read(str(p))[0].mean()), 2) for p in (result.vocal_path, result.instrumental_path)]
            return levels, sorted(p.name for p in out.iterdir()), result

    def test_two_stems(self):
        levels, files, _ = self.split({"Vocals": 0.1, "other": 0.2})
        self.assertEqual((levels, files), ([0.1, 0.2], ["instrumental.wav", "vocals.wav"]))

    def test_drums_bass_and_the_rest_become_one(self):
        levels, files, _ = self.split({"Drums": 0.1, "Bass": 0.2, "Other": 0.3, "Vocals": 0.05})
        self.assertEqual((levels, files), ([0.05, 0.6], ["instrumental.wav", "vocals.wav"]))

    def test_loud_stems_do_not_clip(self):
        self.assertEqual(self.split({"Drums": 0.6, "Bass": 0.9, "Vocals": 0.05})[0], [0.05, 1.0])

    def test_a_song_title_with_vocal_in_it(self):
        self.assertEqual(self.split({"Instrumental": 0.2, "Vocals": 0.1}, "my_(vocal version).wav")[0], [0.1, 0.2])

    def test_the_next_model_is_used_when_one_fails(self):
        first = separation.VOCAL_MODEL_CHAIN["roformer_kim_ft2_bleedless"]
        levels, _, result = self.split({"Vocals": 0.1, "other": 0.2}, broken=(first,))
        self.assertEqual(levels, [0.1, 0.2])
        self.assertNotEqual(result.model_file, first)
        self.assertEqual(len(result.warnings), 1)

    def test_only_the_voice_is_written_when_only_the_voice_is_wanted(self):
        with tempfile.TemporaryDirectory() as tmp, fake_library({"Vocals": 0.1, "other": 0.2}):
            result = separation.separate_vocals(Path(tmp) / "song.wav", Path(tmp) / "out")
            self.assertIsNone(result.instrumental_path)
            self.assertEqual([p.name for p in (Path(tmp) / "out").iterdir()], [result.vocal_path.name])


if __name__ == "__main__":
    unittest.main()
