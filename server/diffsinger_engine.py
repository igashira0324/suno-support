"""DiffSinger (OpenUtau 形式の ONNX 音源) をヘッドレスで歌わせるエンジン。

OpenUtau の GUI を介さず、音源フォルダの ONNX を onnxruntime で直接呼ぶ。

    linguistic.onnx → dur.onnx → pitch.onnx → variance.onnx → acoustic.onnx → vocoder

モデルと音素表の場所は、音源の dsconfig.yaml (と dsdur / dspitch / dsvariance の dsconfig.yaml) から読む。
linguistic が 1 つの音源 (コシラズ) でも、段ごとに分かれた多言語の音源 (CHiAKi) でも同じように歌う。

入力は「絶対時刻つきの音符 + モーラ」の列 (SungNote)。楽譜どおりの時刻に歌わせるため、
OpenUtau の DiffSinger phonemizer と同じ規約で「語」を組む:

  * 語は母音から始まり、次のモーラの頭子音までを含む (例: か|さ → [SP k] [a s] [a])。
    こうすると母音の立ち上がりが音符の頭に揃い、子音は直前の音符の末尾に前借りされる。
    子音を音符の頭に置くと、歌が伴奏より子音の長さぶん遅れて聞こえる。
  * フレーズ (休符で区切った音符の並び) ごとに独立して合成し、絶対時刻の位置に貼る。
    丸め誤差がフレーズをまたいで累積しない。
"""
from __future__ import annotations

import json
import logging
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
import yaml

logger = logging.getLogger("SunoArchitect.DiffSinger")

HEAD_PAD_SEC = 0.30      # フレーズ先頭の無音 (最初の子音を置く場所)
TAIL_PAD_SEC = 0.20      # フレーズ末尾の無音 (リリースを切らないため)
REST_GAP_SEC = 0.06      # これ以上空いたら音符の間を休符として扱う
MAX_NOTE_SEC = 1.0       # これより長い音符は同じ母音で継ぎ足す (長い 1 音素は途中で音が途切れる)
MIN_CONSONANT_FRAMES = 3  # 子音がこれより短いと聞き取れない (約 35ms)

# ピッチの表現量 (OpenUtau の PEXP)。pitch.onnx は拡散モデルで、実行のたびに違う歌い回しを出す。
# 大きいほど揺れが増えるが、楽譜から外れる音符も増える。8 分音符が続く 8 行 (104 音符) を
# 8 回ずつ予測し、母音の区間の高さを楽譜と比べた結果 (2026-10-08、音源コシラズ):
#     表現量  0.5 半音以上外れた音符  伸ばした音の揺れ (標準偏差)
#       1.0        3.1 %                 28 セント
#       0.9        1.9 %                 16 セント
#       0.8        0.1 %                 11 セント
#       0.7        0.1 %                  6 セント
# 1.0 と 0.9 では 1 半音以上外れる音符も 0.6 % あった (最大 4 半音)。0.8 以下では 0。
# 0 では伸ばした音が完全な直線になり、機械的に聞こえる (2026-07 の検証)。
DEFAULT_EXPRESSIVENESS = 0.8
# 母音の高さが楽譜からこれ以上 (半音) 離れた音符があれば、ピッチを予測し直す
# (表現量を 0.8 より上げたときの保険。0.8 では上の計測で 1 度も起きなかった)。
PITCH_TOLERANCE = 0.7
PITCH_ATTEMPTS = 3

# variance.onnx が予測し acoustic.onnx が受け取りうる歌唱パラメータ (音源ごとに有無が違う)。
VARIANCE_PARAMS = ("energy", "breathiness", "voicing", "tension")
STAGES = ("dur", "pitch", "variance")


class DiffSingerNotInstalled(RuntimeError):
    """音源またはボコーダが見つからない。"""


@dataclass
class SungNote:
    """1 モーラを 1 音符で歌う指定。時刻は曲頭からの秒。"""
    start: float
    end: float
    pitch: int            # MIDI ノート番号
    kana: str             # 表示用 (例 "きゃ")
    phonemes: List[str]   # 音源の音素 (例 ["ky", "a"])。伸ばしは母音だけ


@dataclass
class _Word:
    phonemes: List[str]
    start: float
    end: float
    pitch: Optional[int]  # None = 休符


class DiffSingerVoice:
    """音源 1 つぶんの辞書と ONNX セッション。セッションは初回の合成時に読み込む。

    vocoder_path を省くと、音源に入っているボコーダー (dsconfig.yaml の vocoder) を使う。
    language は多言語の音源で歌う言語、stage_steps は段ごとの拡散の段数 ({"pitch": 10} など。省いた段は render の steps)。
    """

    def __init__(self, voicebank_dir: Path, vocoder_path: Optional[Path] = None, *, language: str = "ja",
                 stage_steps: Optional[Dict[str, int]] = None) -> None:
        self.dir = Path(voicebank_dir)
        self.vocoder_path = Path(vocoder_path) if vocoder_path else None
        self.language = language
        self.stage_steps = dict(stage_steps or {})
        self._sessions: Dict[Path, object] = {}
        self._lock = threading.Lock()
        self._loaded = False

    # ── 導入状況 ────────────────────────────────────────────────────────────
    def _files(self) -> Dict[str, Path]:
        """設定に書いてあるファイルの場所。linguistic と音素表は段ごとに引く (同じファイルを指していてよい)。"""
        def read(folder: Path) -> dict:
            path = folder / "dsconfig.yaml"
            return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}) if path.exists() else {}

        def at(folder: Path, name: str) -> Path:
            return Path(os.path.normpath(folder / name))
        root = read(self.dir)
        files = {"config": self.dir / "dsconfig.yaml", "acoustic": at(self.dir, root.get("acoustic", "acoustic.onnx")),
                 "phonemes_acoustic": at(self.dir, root.get("phonemes", "phonemes.txt"))}
        speakers = {"acoustic": (self.dir, root)}
        for stage in STAGES:
            folder = self.dir / f"ds{stage}"
            config = read(folder)
            files[f"config_{stage}"] = folder / "dsconfig.yaml"
            files[stage] = at(folder, config.get(stage, f"{stage}.onnx"))
            files[f"linguistic_{stage}"] = at(folder, config.get("linguistic", "linguistic.onnx"))
            files[f"phonemes_{stage}"] = at(folder, config.get("phonemes", "phonemes.txt"))
            speakers[stage] = (folder, config)
        for stage, (folder, config) in speakers.items():
            if config.get("speakers"):                          # 多話者の作りの音源。声は 1 人目を使う
                files[f"speaker_{stage}"] = at(folder, f"{config['speakers'][0]}.emb")
        if root.get("languages"):
            files["languages"] = at(self.dir, root["languages"])
        own = self.dir / "dsdur" / f"dsdict-{self.language}.yaml"
        files["dictionary"] = own if own.exists() else self.dir / "dsdur" / "dsdict.yaml"
        files["vocoder"] = self.vocoder_path or self._own_vocoder(root)
        return files

    def _own_vocoder(self, root: dict) -> Path:
        folder = self.dir / str(root.get("vocoder", "dsvocoder"))
        config = folder / "vocoder.yaml"
        named = (yaml.safe_load(config.read_text(encoding="utf-8")) or {}).get("model") if config.exists() else None
        return folder / (named or "vocoder.onnx")

    def missing_files(self) -> List[str]:
        return [str(p) for p in dict.fromkeys(self._files().values()) if not p.exists()]

    def is_ready(self) -> bool:
        return not self.missing_files()

    # ── 辞書 (ONNX を読まずに使える) ─────────────────────────────────────────
    def _load_dictionary(self) -> None:
        if self._loaded:
            return
        missing = self.missing_files()
        if missing:
            raise DiffSingerNotInstalled("DiffSinger の音源が見つかりません: " + ", ".join(missing))
        self.files = self._files()
        config = yaml.safe_load(self.files["config"].read_text(encoding="utf-8"))
        self.sample_rate = int(config["sample_rate"])
        self.hop_size = int(config["hop_size"])
        self.fps = self.sample_rate / self.hop_size
        self.max_depth = float(config.get("max_depth", 0.4))
        # メルの対数の底。音源 (acoustic) は dsconfig の mel_base、ボコーダーは vocoder.yaml の mel_base
        # (無ければ OpenUtau と同じく 10)。底が違えば換算しないと、高域が 20-30 dB 落ちてこもった声になる
        # (2026-12-10: コシラズは e、コミュニティボコーダーは 10。自然な歌声の再合成で帯域誤差 12 dB → 0.7 dB)。
        vocoder_yaml = self.files["vocoder"].parent / "vocoder.yaml"
        vocoder_config = (yaml.safe_load(vocoder_yaml.read_text(encoding="utf-8"))
                          if vocoder_yaml.exists() else {}) or {}
        acoustic_base = str(config.get("mel_base", "10"))
        vocoder_base = str(vocoder_config.get("mel_base", "10"))
        self.mel_to_vocoder = 1.0
        if acoustic_base == "e" and vocoder_base == "10":
            self.mel_to_vocoder = float(np.log10(np.e))
        elif acoustic_base == "10" and vocoder_base == "e":
            self.mel_to_vocoder = float(np.log(10.0))
        self.token_ids = {stage: self._read_phonemes(self.files[f"phonemes_{stage}"]) for stage in ("acoustic", *STAGES)}
        self.token_id = self.token_ids["acoustic"]
        self.language_id = (json.loads(self.files["languages"].read_text(encoding="utf-8")) if "languages" in self.files else {})
        self.speaker = {stage: np.fromfile(self.files[f"speaker_{stage}"], dtype="<f4")
                        for stage in ("acoustic", *STAGES) if f"speaker_{stage}" in self.files}
        dsdict = yaml.safe_load(self.files["dictionary"].read_text(encoding="utf-8"))
        self.vowels = {str(s["symbol"]) for s in dsdict.get("symbols", [])
                       if s.get("type") == "vowel" and str(s["symbol"]) in self.token_id}
        # 書記素 → 音素。同じ書記素に複数の読みがあれば、音源が持つ音素だけで書ける最初のもの。
        # YAML は `no` を False と読むので、文字列でない書記素 (ローマ字) は捨てる。
        self.grapheme_phonemes: Dict[str, List[str]] = {}
        for entry in dsdict.get("entries", []):
            grapheme, phones = entry.get("grapheme"), [str(p) for p in entry.get("phonemes", [])]
            if not isinstance(grapheme, str) or grapheme in self.grapheme_phonemes:
                continue
            if phones and all(p in self.token_id for p in phones):
                self.grapheme_phonemes[grapheme] = phones
        self._loaded = True

    @staticmethod
    def _read_phonemes(path: Path) -> Dict[str, int]:
        """音素 → 番号。1 行に 1 つの .txt (番号は行の順) か、番号つきの .json。"""
        text = path.read_text(encoding="utf-8")
        if path.suffix == ".json":
            return {str(k): int(v) for k, v in json.loads(text).items()}
        return {p: i for i, p in enumerate(line.strip() for line in text.splitlines() if line.strip())}

    def phonemes_for(self, grapheme: str) -> Optional[List[str]]:
        self._load_dictionary()
        return self.grapheme_phonemes.get(grapheme)

    def is_vowel(self, phoneme: str) -> bool:
        self._load_dictionary()
        return phoneme in self.vowels

    # ── ONNX ────────────────────────────────────────────────────────────────
    def _session(self, name: str):
        path = self.files[name]
        with self._lock:
            if path not in self._sessions:                      # 段が同じファイルを指していれば、読み込みは 1 回
                import onnxruntime as ort

                options = ort.SessionOptions()
                options.log_severity_level = 3
                # モデルは小さく CPU で足りる。GPU は YuE2 / ACE-Step に空けておく。
                self._sessions[path] = ort.InferenceSession(
                    str(path), options, providers=["CPUExecutionProvider"])
            return self._sessions[path]

    def _run(self, name: str, feeds: Dict[str, np.ndarray]) -> Dict[str, np.ndarray]:
        """モデルが宣言している入力だけを渡して実行する (音源ごとに入力の有無が違う)。"""
        session = self._session(name)
        accepted = {i.name for i in session.get_inputs()}
        if "spk_embed" in accepted:
            if name not in self.speaker:
                raise DiffSingerNotInstalled(f"音源の設定に話者 (speakers) がありません: {name}")
            length = feeds["ph_midi" if name == "dur" else "f0" if name == "acoustic" else "pitch"].shape[1]
            feeds = {**feeds, "spk_embed": np.tile(self.speaker[name], (1, length, 1))}
        outputs = [o.name for o in session.get_outputs()]
        values = session.run(outputs, {k: v for k, v in feeds.items() if k in accepted})
        return dict(zip(outputs, values))

    # ── 語の組み立て ────────────────────────────────────────────────────────
    def _split_mora(self, phonemes: Sequence[str]) -> Tuple[List[str], List[str]]:
        """モーラを (頭子音, 母音以降) に分ける。母音が無いモーラ (っ) は全体を後者にする。"""
        for index, phoneme in enumerate(phonemes):
            if phoneme in self.vowels:
                return list(phonemes[:index]), list(phonemes[index:])
        return [], list(phonemes)

    def _build_words(self, notes: Sequence[SungNote]) -> Tuple[List[_Word], float]:
        split = [self._split_mora(note.phonemes) for note in notes]
        phrase_start = notes[0].start - HEAD_PAD_SEC
        words = [_Word(["SP"] + split[0][0], phrase_start, notes[0].start, None)]
        for index, note in enumerate(notes):
            nucleus = split[index][1]
            following = notes[index + 1] if index + 1 < len(notes) else None
            next_onset = split[index + 1][0] if following else []
            contiguous = following is not None and following.start - note.end < REST_GAP_SEC
            sung_end = following.start if contiguous else note.end
            # 長い音符は同じ母音を継ぎ足す。子音を打ち直さないので「こ・こ・こ」にはならない。
            pieces = max(1, int(np.ceil((sung_end - note.start) / MAX_NOTE_SEC)))
            piece = (sung_end - note.start) / pieces
            for k in range(pieces):
                phones = list(nucleus) if k == 0 else [nucleus[-1]]
                if k == pieces - 1 and contiguous:
                    phones += next_onset
                words.append(_Word(phones, note.start + k * piece, note.start + (k + 1) * piece,
                                   note.pitch))
            if following is not None and not contiguous:
                words.append(_Word(["SP"] + next_onset, note.end, following.start, None))
        words.append(_Word(["SP"], notes[-1].end, notes[-1].end + TAIL_PAD_SEC, None))
        return words, phrase_start

    @staticmethod
    def _fill_rest_pitch(words: Sequence[_Word]) -> List[int]:
        """休符の語にも隣の音符の高さを入れる (0 を渡すとピッチモデルが破綻する)。"""
        voiced = [i for i, w in enumerate(words) if w.pitch is not None]
        if not voiced:
            return [60] * len(words)
        return [int(words[min(voiced, key=lambda v: abs(v - i))].pitch) for i in range(len(words))]

    @staticmethod
    def _scale_durations(predicted: np.ndarray, word_div: Sequence[int], word_dur: Sequence[int],
                         is_consonant: Sequence[bool]) -> List[int]:
        """dur.onnx の予測を、語ごとに指定フレーム数へ収める (語の境界 = 音符の頭は動かさない)。"""
        durations: List[int] = []
        cursor = 0
        for count, total in zip(word_div, word_dur):
            segment = np.clip(predicted[cursor: cursor + count], 1.0, None)
            scaled = np.maximum(1, np.round(segment * (total / segment.sum()))).astype(int)
            consonant = list(is_consonant[cursor: cursor + count])
            # 子音が潰れないよう、語の先頭 (母音) から借りて下限まで伸ばす。
            for k in range(1, count):
                if consonant[k] and scaled[k] < MIN_CONSONANT_FRAMES:
                    lend = min(MIN_CONSONANT_FRAMES - scaled[k], max(0, scaled[0] - MIN_CONSONANT_FRAMES))
                    scaled[k] += lend
                    scaled[0] -= lend
            # 丸めの過不足は最も長い音素で 1 フレームずつ吸収し、語の長さを厳密に守る
            # (呼び出し側が total >= count を保証するので必ず収束する)。
            diff = total - int(scaled.sum())
            while diff != 0:
                longest = int(np.argmax(scaled))
                step = 1 if diff > 0 else -1
                scaled[longest] += step
                diff -= step
            durations.extend(int(x) for x in scaled)
            cursor += count
        return durations

    # ── 合成 ────────────────────────────────────────────────────────────────
    def _worst_note_error(self, pitch: np.ndarray, words: Sequence[_Word],
                          ph_dur: Sequence[int]) -> float:
        """予測したピッチ曲線が楽譜から最も外れている音符の、外れ幅 (半音)。

        語の先頭の音素 (母音か撥音) の区間だけを見る。その後ろは次のモーラの子音で、予測値は
        大きく下がったり次の音符の高さへ先に動いたりするが、無声子音なら音にならない。
        母音の頭 30% は前の音からの移り変わりなので除く。
        """
        worst, index, frame = 0.0, 0, 0
        for word in words:
            nucleus = int(ph_dur[index])
            if word.pitch is not None and (word.phonemes[0] in self.vowels or word.phonemes[0].split("/")[-1] == "N"):
                a = frame + int(0.3 * nucleus)
                b = max(frame + int(0.9 * nucleus), a + 1)
                worst = max(worst, abs(float(np.median(pitch[a:b])) - word.pitch))
            frame += int(sum(ph_dur[index: index + len(word.phonemes)]))
            index += len(word.phonemes)
        return worst

    def render_phrase(self, notes: Sequence[SungNote], *, steps: int = 20,
                      expressiveness: float = DEFAULT_EXPRESSIVENESS, style=None) -> Tuple[np.ndarray, float]:
        """1 フレーズを歌わせ、(モノラル波形, 波形の先頭が曲のどの時刻か) を返す。

        expressiveness はピッチの表現量 (DEFAULT_EXPRESSIVENESS の説明を参照)。
        style は歌い回しの設計図。曲頭からの秒の列を渡すと値を返す 3 つのメソッドを持つ:
        pitch(times, 予測した高さ) → 高さ (MIDI)、tension(times) → 声の張りの足し分、gain(times) → 音量 (dB)。
        """
        self._load_dictionary()
        words, phrase_start = self._build_words(notes)

        def frame(t: float) -> int:
            return int(round((t - phrase_start) * self.fps))

        word_div = [len(w.phonemes) for w in words]
        # 各音素に最低 1 フレーム。svs_melody が音符の下限を保証するので通常は効かない。
        word_dur = [max(len(w.phonemes), frame(w.end) - frame(w.start)) for w in words]
        sung = [p for w in words for p in w.phonemes]
        tokens = {stage: np.array([[table[p] for p in sung]], dtype=np.int64) for stage, table in self.token_ids.items()}
        # 多言語の音源の音素は「ja/a」の形。言語の付かない音素 (SP・AP・cl) は 0
        languages = np.array([[self.language_id.get(p.split("/")[0], 0) if "/" in p else 0 for p in sung]], dtype=np.int64)
        is_consonant = [p not in self.vowels and p != "SP" for w in words for p in w.phonemes]
        word_pitch = self._fill_rest_pitch(words)
        ph_midi = [pitch for w, pitch in zip(words, word_pitch) for _ in w.phonemes]
        total_frames = int(sum(word_dur))
        step_count = {stage: np.array(self.stage_steps.get(stage, steps), dtype=np.int64) for stage in ("acoustic", *STAGES)}
        frames_of = lambda value, dtype=np.float32: np.full((1, total_frames), value, dtype=dtype)  # noqa: E731

        by_word = {"word_div": np.array([word_div], dtype=np.int64), "word_dur": np.array([word_dur], dtype=np.int64)}
        encoded: Dict[Path, Dict[str, np.ndarray]] = {}

        def encode(stage: str, more: Optional[dict] = None) -> Dict[str, np.ndarray]:
            path = self.files[f"linguistic_{stage}"]
            if path not in encoded:
                encoded[path] = self._run(f"linguistic_{stage}", {"tokens": tokens[stage], "languages": languages,
                                                                  **by_word, **(more or {})})
            return encoded[path]
        linguistic = encode("dur")
        predicted = self._run("dur", {
            "encoder_out": linguistic["encoder_out"], "x_masks": linguistic["x_masks"],
            "ph_midi": np.array([ph_midi], dtype=np.int64)})["ph_dur_pred"][0]
        ph_dur = np.array([self._scale_durations(predicted, word_div, word_dur, is_consonant)],
                          dtype=np.int64)

        # pitch.onnx / variance.onnx の pitch は MIDI 音高 (半音) 単位。Hz を渡すのは acoustic と
        # vocoder だけ (単位を取り違えてもエラーにならず、音だけが壊れる)。
        pitch_feeds = {
            "encoder_out": encode("pitch", {"ph_dur": ph_dur})["encoder_out"], "ph_dur": ph_dur,
            "note_midi": np.array([word_pitch], dtype=np.float32),
            "note_rest": np.array([[w.pitch is None for w in words]], dtype=bool),
            "note_dur": np.array([word_dur], dtype=np.int64),
            "pitch": frames_of(0.0), "expr": frames_of(expressiveness),
            "retake": frames_of(True, bool), "steps": step_count["pitch"]}
        # 予測は毎回違うので、楽譜から外れた音符があれば引き直し、最も外れの小さい回を使う。
        pitch, worst = None, float("inf")
        for attempt in range(PITCH_ATTEMPTS):
            candidate = self._run("pitch", pitch_feeds)["pitch_pred"]
            error = self._worst_note_error(candidate[0], words, ph_dur[0])
            if error < worst:
                pitch, worst = candidate, error
            if error <= PITCH_TOLERANCE:
                break
        if worst > PITCH_TOLERANCE:
            logger.info(f"Pitch prediction still {worst:.1f} semitones off the score on one note "
                        f"after {PITCH_ATTEMPTS} attempts; using the closest attempt.")
        times = phrase_start + (np.arange(total_frames) + 0.5) / self.fps
        if style is not None:
            pitch = np.asarray(style.pitch(times, pitch[0]), dtype=np.float32)[None]
        f0 = (440.0 * (2.0 ** ((pitch - 69.0) / 12.0))).astype(np.float32)

        variance_inputs = {i.name for i in self._session("variance").get_inputs()}
        seeded = [p for p in VARIANCE_PARAMS if p in variance_inputs]
        variance = self._run("variance", {
            "encoder_out": encode("variance", {"ph_dur": ph_dur})["encoder_out"], "ph_dur": ph_dur, "pitch": pitch.astype(np.float32),
            **{p: frames_of(0.0) for p in seeded},
            "retake": np.ones((1, total_frames, max(1, len(seeded))), dtype=bool),
            "steps": step_count["variance"]})
        if style is not None and "tension_pred" in variance:
            variance["tension_pred"] = variance["tension_pred"] + np.asarray(style.tension(times), dtype=np.float32)[None]
        mel = self._run("acoustic", {
            "tokens": tokens["acoustic"], "languages": languages, "durations": ph_dur, "f0": f0,
            **{name[: -len("_pred")]: value.astype(np.float32) for name, value in variance.items()
               if name.endswith("_pred")},
            "gender": frames_of(0.0), "velocity": frames_of(1.0),
            "depth": np.array(self.max_depth, dtype=np.float32), "steps": step_count["acoustic"]})["mel"]
        mel = (mel * np.float32(self.mel_to_vocoder)).astype(np.float32)
        waveform = self._run("vocoder", {"mel": mel, "f0": f0})["waveform"][0]
        if style is not None:
            at = phrase_start + np.arange(len(waveform)) / self.sample_rate
            waveform = waveform * 10 ** (np.interp(at, times, style.gain(times)) / 20)
        return waveform.astype(np.float32), phrase_start

    def render_song(self, phrases: Sequence[Sequence[SungNote]], total_seconds: float, *,
                    steps: int = 20, expressiveness: float = DEFAULT_EXPRESSIVENESS, style=None,
                    on_phrase: Optional[Callable[[int, int], None]] = None) -> np.ndarray:
        """全フレーズを合成し、曲の長さぶんのモノラル波形に絶対時刻で貼り付ける。"""
        self._load_dictionary()
        last_end = max((p[-1].end for p in phrases if p), default=0.0) + TAIL_PAD_SEC
        song = np.zeros(int(np.ceil(max(total_seconds, last_end) * self.sample_rate)), dtype=np.float32)
        for index, phrase in enumerate(phrases):
            if on_phrase:
                on_phrase(index, len(phrases))
            if not phrase:
                continue
            waveform, phrase_start = self.render_phrase(phrase, steps=steps,
                                                        expressiveness=expressiveness, style=style)
            offset = int(round(phrase_start * self.sample_rate))
            if offset < 0:  # 曲頭より前にはみ出す頭の無音は捨てる
                waveform, offset = waveform[-offset:], 0
            end = min(len(song), offset + len(waveform))
            song[offset:end] += waveform[: end - offset]
        return song
