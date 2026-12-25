"""歌声の分離 (python-audio-separator)。YuE2 Studio の hybrid、ACE-Step 歌付与、ボーカル分離が共用する。

separate_vocals は歌声だけを、split_song は歌声と伴奏の両方を書き出す。

既定は Mel-Band RoFormer (Kim FT2 Bleedless)。audio-separator の公開スコアでは RoFormer 系が
htdemucs_ft より歌声 SDR で平均 2 dB 以上高く (Kim FT 11.5 / BS-RoFormer 11.6 対 htdemucs_ft 9.2)、
ブリード (伴奏の混入) が少ないほど、別の伴奏で歌った歌声を元インストに重ねたときの濁りが減る。
モデルの取得や VRAM で失敗したら順に後続候補へ落ち、最後は従来の htdemucs_ft を使う。

呼び出し側で GPU の直列化 (YuE2 の _gpu_slot など) を行うこと。ここでは行わない。
"""
from __future__ import annotations

import gc
import logging
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

from core.config import settings
from roformer_speed import speed_up

logger = logging.getLogger("SunoArchitect.Separation")

# 優先順。キー名は設定 (VOCAL_SEPARATOR_MODEL) で選べる。値は audio-separator のモデルファイル名。
VOCAL_MODEL_CHAIN = {
    "roformer_kim_ft2_bleedless": "mel_band_roformer_kim_ft2_bleedless_unwa.ckpt",
    "roformer_kim": "vocals_mel_band_roformer.ckpt",
    "bs_roformer_viperx_1296": "model_bs_roformer_ep_368_sdr_12.9628.ckpt",
    "htdemucs_ft": "htdemucs_ft.yaml",
}
MODEL_LABELS = {
    "roformer_kim_ft2_bleedless": "Mel-Band RoFormer (Kim FT2 Bleedless)",
    "roformer_kim": "Mel-Band RoFormer (Kim)",
    "bs_roformer_viperx_1296": "BS-RoFormer (viperx 1296)",
    "htdemucs_ft": "Demucs htdemucs_ft",
}


@dataclass
class SeparationResult:
    vocal_path: Path
    model_key: str
    model_file: str
    seconds: float
    warnings: List[str] = field(default_factory=list)
    instrumental_path: Optional[Path] = None      # split_song だけが書く
    rest: List[Path] = field(default_factory=list)

    @property
    def label(self) -> str:
        return MODEL_LABELS.get(self.model_key, self.model_key)


def _release_cuda() -> None:
    """長命なサーバプロセス内で動くので、torch のキャッシュアロケータが抱えた VRAM を返す。"""
    gc.collect()
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception as exc:  # noqa: BLE001 - 解放失敗は致命的でない
        logger.warning(f"Could not release CUDA cache after separation: {exc}")


_kept: Optional[dict] = None             # keep_loaded() のあいだだけ、読み込んだモデルを入れておく {モデルのファイル: Separator}


@contextmanager
def keep_loaded():
    """何曲も続けて歌声を取り出すあいだ、読み込んだモデルを使い回す (2 曲目から、読み込みの 3〜5 秒が要らない)。抜けると GPU のメモリーを返す。"""
    global _kept
    _kept = {}
    try:
        yield
    finally:
        _kept = None
        _release_cuda()


def _stem_files(out_dir: Path, names: List[str]) -> Tuple[Optional[Path], List[Path]]:
    """書き出されたファイルを (歌声, それ以外) に分ける。ファイル名は「曲名_(Vocals)_モデル名.wav」の形。"""
    vocal, rest = None, []
    for name in names:
        path = Path(name) if Path(name).is_absolute() else out_dir / name
        stem = path.name.lower().rsplit("_(", 1)[-1]          # 曲名のほうに vocal と入っていても間違えない
        if vocal is None and stem.startswith("vocal"):
            vocal = path
        else:
            rest.append(path)
    return vocal, rest


def _run_model(model_file: str, input_path: Path, out_dir: Path, both: bool = False) -> Tuple[Path, List[Path]]:
    """モデルを 1 つ動かす。both なら歌声以外のステムも書き出す。"""
    from audio_separator.separator import Separator

    kwargs = dict(output_dir=str(out_dir), output_format="wav",
                  use_autocast=bool(settings.separator_autocast))
    if settings.separator_model_dir:
        kwargs["model_file_dir"] = str(settings.separator_model_dir)
    if settings.separator_overlap and settings.separator_overlap > 0:
        # Only the MDXC (RoFormer) architecture reads these; Demucs ignores them.
        # batch_size 1 with overlap 8 reproduced the library default bit-exactly (measured 2026-11-15).
        kwargs["mdxc_params"] = {"segment_size": 256, "override_model_segment_size": False,
                                 "batch_size": 1, "overlap": int(settings.separator_overlap), "pitch_shift": 0}
    separator = None if both or _kept is None else _kept.pop(model_file, None)
    try:
        # 歌声だけ書き出す (伴奏ステムは使わないので時間とディスクの節約)。
        # モデルによってはステム名を解決できず失敗するので、その場合は全ステム出力で再試行する。
        try:
            if separator is None:
                separator = Separator(output_single_stem=None if both else "Vocals", **kwargs)
                separator.load_model(model_filename=model_file)
                speed_up(separator)
            else:
                separator.output_dir = separator.model_instance.output_dir = str(out_dir)
            names = separator.separate(str(input_path))
            if _kept is not None and not both:
                _kept[model_file] = separator
        except Exception as single_exc:  # noqa: BLE001
            if both:
                raise
            logger.info(f"single-stem separation failed for {model_file} ({single_exc}); retrying with all stems")
            del separator
            separator = None
            _release_cuda()
            separator = Separator(**kwargs)
            separator.load_model(model_filename=model_file)
            names = separator.separate(str(input_path))
        vocal, rest = _stem_files(out_dir, list(names or []))
        if vocal is None or not vocal.exists() or (both and not rest):
            raise RuntimeError(f"{model_file} did not produce the stems needed (outputs: {names})")
        return vocal, rest
    finally:
        del separator
        _release_cuda()


def candidate_models(preferred: Optional[str] = None, allow_fallback: bool = True) -> List[str]:
    first = preferred or settings.vocal_separator_model
    if first not in VOCAL_MODEL_CHAIN:
        logger.warning(f"Unknown vocal separator model '{first}'; using the default chain")
        first = next(iter(VOCAL_MODEL_CHAIN))
    chain = [first]
    if allow_fallback:
        chain += [key for key in VOCAL_MODEL_CHAIN if key != first]
    return chain


def separate_vocals(input_path: Path, out_dir: Path, *, model: Optional[str] = None,
                    allow_fallback: bool = True) -> SeparationResult:
    """`input_path` から歌声ステムだけを取り出して `out_dir` に書く。

    失敗したモデルは warnings に残し、次の候補へ進む。全滅したら RuntimeError。
    """
    return _separate(input_path, out_dir, model, allow_fallback, both=False)


def split_song(input_path: Path, out_dir: Path) -> SeparationResult:
    """曲を歌声と伴奏に分け、`out_dir` の vocals.wav と instrumental.wav に書く。"""
    result = _separate(input_path, out_dir, None, True, both=True)
    vocals, instrumental = out_dir / "vocals.wav", out_dir / "instrumental.wav"
    result.vocal_path.replace(vocals)
    _join(result.rest, instrumental)
    result.vocal_path, result.instrumental_path, result.rest = vocals, instrumental, []
    return result


def _join(stems: List[Path], target: Path) -> None:
    """歌声以外のステムを 1 本の伴奏にまとめる (Demucs はドラム・ベース・その他に分かれる)。"""
    if len(stems) == 1:
        stems[0].replace(target)
        return
    import numpy as np
    import soundfile as sf

    parts = [sf.read(str(path), always_2d=True, dtype="float32") for path in stems]
    length = min(len(audio) for audio, _ in parts)
    mixed = sum(audio[:length] for audio, _ in parts)
    peak = float(np.max(np.abs(mixed))) if length else 0.0
    sf.write(str(target), mixed / peak if peak > 1.0 else mixed, parts[0][1])
    for path in stems:
        path.unlink(missing_ok=True)


def _separate(input_path: Path, out_dir: Path, model: Optional[str], allow_fallback: bool, both: bool) -> SeparationResult:
    out_dir.mkdir(parents=True, exist_ok=True)
    warnings: List[str] = []
    errors: List[str] = []
    for key in candidate_models(model, allow_fallback):
        model_file = VOCAL_MODEL_CHAIN[key]
        started = time.time()
        try:
            vocal, rest = _run_model(model_file, input_path, out_dir, both)
        except Exception as exc:  # noqa: BLE001 - 次の候補へ
            reason = str(exc).strip().splitlines()[-1] if str(exc).strip() else type(exc).__name__
            logger.warning(f"Vocal separation with {model_file} failed: {reason}")
            errors.append(f"{MODEL_LABELS.get(key, key)}: {reason[:200]}")
            warnings.append(f"歌声分離モデル {MODEL_LABELS.get(key, key)} が使えなかったため、次の候補に切り替えました（{reason[:120]}）。")
            continue
        elapsed = time.time() - started
        logger.info(f"Vocal separation done with {model_file} in {elapsed:.1f}s -> {vocal.name}")
        return SeparationResult(vocal_path=vocal, model_key=key, model_file=model_file,
                                seconds=round(elapsed, 1), warnings=warnings, rest=rest)
    raise RuntimeError("歌声の分離に失敗しました: " + " / ".join(errors))
