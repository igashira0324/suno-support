"""「元の伴奏 + 歌」を、ACE-Step 1.5 に途中のノイズ量から作り直させて、声と伴奏を一つの演奏になじませる (試作)。

    ace-step/.venv rerender.py ov_xxxxxxxx --voice vc_compose --mode mix   --start 0.4 0.5 0.6
    ace-step/.venv rerender.py ov_xxxxxxxx --voice vc_compose --mode voice --start 0.5 --model base

x_t = t × ノイズ + (1 − t) × 元の音。t = start から 0 まで戻すので、start が小さいほど元に近い (0 = 元のまま、1 = 新しく作る)。
  mix    伴奏 + 歌を元の音にする。歌詞と曲の説明だけを条件にする
  cover  同じ。さらに、元の音から取った 5 Hz の譜面 (cover の条件) も渡す
  voice  歌だけを元の音にして、伴奏を聞かせながら歌のトラックを作り直す (lego の条件。base だけ)。伴奏には触らない
  band   伴奏だけを元の音にして、歌を聞かせながら伴奏を作り直す (complete の条件。base だけ)。歌には触らない。--sung で聞かせる歌を渡す
  layer  伴奏 + 歌を聞かせて、新しいトラック (--track STRINGS など) を何もない所から作る (start は 1)
歌っていない所は --rest のノイズ量にとどめる (既定は start と同じ)。フレームごとに戻し始める時刻を変えるだけなので、つなぎ目はできない。
出力: work/<ov_…>/<名前>/{render.wav, job.json}
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
V3 = ROOT / "research" / "vocal_add_v3" / "work"
sys.path[:0] = [str(ROOT / "ace-step"), str(ROOT / "server")]
SR = 48000
FRAME = 1920                                     # 潜在 1 フレーム = 48 kHz の 1920 サンプル (25 Hz)
# turbo が覚えている時刻だけを使う (8 段の蒸留。shift 3)
TURBO = [1.0, 0.9545454545454546, 0.9, 0.8333333333333334, 0.75, 0.6428571428571429, 0.5, 0.3]
BAND_CAPTION = ("The accompaniment of an emotional J-pop song: expressive piano, soft strings, warm bass and live drums, gentle in the verses, "
                "wide and uplifting in the chorus, leaving room for the lead vocal. Instrumental backing track, no vocals, clean studio mix.")
CAPTION = ("An emotional J-pop song with a clear, expressive female lead vocal singing in Japanese, natural breathing and vibrato, "
           "polished studio production, warm vocal reverb, piano, guitars, strings, bass and drums.")


class Lease:
    """このワークスペース共通の GPU の利用予約。"""

    def __enter__(self):
        from gpu_lease_holder import BackendGpuLease, lease_paths
        self.lease = BackendGpuLease(*lease_paths())
        until = time.time() + 300
        while not self.lease.acquire("歌付与の試作 (research/vocal_add_v4)"):
            if time.time() > until:
                raise SystemExit(f"GPU はほかの作業が使用中です: {self.lease.other_holder()}")
            time.sleep(5)
        self.stop = threading.Event()
        threading.Thread(target=self._beat, daemon=True).start()
        return self

    def _beat(self):
        while not self.stop.wait(20):
            self.lease.refresh()

    def __exit__(self, *_):
        self.stop.set()
        self.lease.release()


def load_audio(path):
    import numpy as np
    import soundfile as sf
    import torch
    import torchaudio
    x, sr = sf.read(str(path), dtype="float32", always_2d=True)
    x = torch.from_numpy(np.ascontiguousarray(x.T))
    x = x.repeat(2, 1) if x.shape[0] == 1 else x[:2]
    return torchaudio.functional.resample(x, sr, SR) if sr != SR else x


def tagged_lyrics(plan: dict, kana: bool, sung: list = None, moods: dict = None) -> str:
    """区間の見出しつきの歌詞。前奏・間奏・後奏も書く。sung = 区間ごとの行 (歌詞を差し替えた楽譜のもの)、moods = {区間の番号: 見出しに添える歌い方}"""
    out, at = [], 0.0
    for k, s in enumerate(plan["sections"]):
        if s["start"] - at > 6:
            out.append("[Intro]" if k == 0 else "[Instrumental Interlude]")
        rows = sung[k] if sung else ["".join(m["kana"] for m in ln["morae"]) if kana else ln["text"] for ln in s["lines"]]
        mood = (moods or {}).get(k)
        out.append(f"[{s['label'].split()[0]}{' - ' + mood if mood else ''}]\n" + "\n".join(rows))
        at = s["end"]
    if plan["duration"] - at > 6:
        out.append("[Outro - Instrumental]")
    return "\n\n".join(out)


def noise_levels(plan: dict, frames: int, start: float, rest: float, edge: float = 0.6):
    """フレームごとの戻し始める時刻。歌の区間は start、ほかは rest。境は edge 秒かけて移す。"""
    import numpy as np
    at = (np.arange(frames) + 0.5) * FRAME / SR
    sung = np.zeros(frames)
    for s in plan["sections"]:
        sung = np.maximum(sung, np.clip(np.minimum(at - (s["start"] - 1.0), (s["end"] + 1.0) - at) / edge + 0.5, 0, 1))
    return rest + (start - rest) * sung


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--voice", default="vc_compose", help="v3 の版の名前 (work/fs_<task>/<名前>/vocal.wav)")
    ap.add_argument("--source", type=Path, help="作り直す元の音を直接渡す (WAV)")
    ap.add_argument("--backing", type=Path, help="伴奏を差し替える (WAV。音量は版のミックスに合わせておく)。省くと元の伴奏")
    ap.add_argument("--mode", default="mix", choices=["mix", "cover", "voice", "band", "layer"])
    ap.add_argument("--model", default="base", choices=["base", "turbo"])
    ap.add_argument("--start", nargs="+", type=float, default=[0.5])
    ap.add_argument("--rest", type=float, help="歌っていない所のノイズ量")
    ap.add_argument("--steps", type=int, default=30, help="start から 0 までの段数 (base)")
    ap.add_argument("--guidance", nargs="+", type=float, default=[5.0])
    ap.add_argument("--shift", type=float, default=3.0)
    ap.add_argument("--seeds", nargs="+", type=int, default=[1])
    ap.add_argument("--sung", type=Path, help="聞かせる歌を差し替える (WAV)")
    ap.add_argument("--caption")
    ap.add_argument("--moods", nargs="*", default=[], help='区間の見出しに添える歌い方。例: 0=whispered 5=powerful  (区間は 0 から)')
    ap.add_argument("--kana", action="store_true", help="歌詞をかなで渡す")
    ap.add_argument("--track", default="VOCALS", help="voice・layer で作るトラックの名前 (VOCALS, BACKING_VOCALS, STRINGS, SYNTH …)")
    ap.add_argument("--like", type=Path, help="声の見本 (WAV)")
    ap.add_argument("--tag", default="")
    a = ap.parse_args()
    a.caption = a.caption or (BAND_CAPTION if a.mode == "band" else CAPTION)

    import numpy as np
    import soundfile as sf
    import torch
    plan = json.loads((V3 / f"cs_{a.task}" / "plan.json").read_text(encoding="utf-8"))
    out = HERE / "work" / a.task
    out.mkdir(parents=True, exist_ok=True)
    words = V3 / f"fs_{a.task}" / a.voice / "score.json"                       # 歌詞を差し替えて歌った版なら、その歌詞を渡す
    words = json.loads(words.read_text(encoding="utf-8")) if words.exists() else {}
    voice = load_audio(V3 / f"fs_{a.task}" / a.voice / "vocal.wav")
    sung = load_audio(a.sung) if a.sung else voice
    # 伴奏は、版のミックスから歌を引いて取り出す (ピークを収めるために下げた分も同じになる。元のファイルのままだと歌が 6.5 dB 小さかった)
    backing = load_audio(a.backing) if a.backing else load_audio(V3 / f"fs_{a.task}" / a.voice / "mix.wav") - voice
    n = min(backing.shape[1], voice.shape[1]) // FRAME * FRAME
    backing, voice, sung = backing[:, :n], voice[:, :n], torch.nn.functional.pad(sung[:, :n], (0, max(0, n - sung.shape[1])))
    if a.mode == "layer":
        source = torch.zeros_like(voice)
    elif a.source:
        source = load_audio(a.source)[:, :n]
        source = torch.nn.functional.pad(source, (0, n - source.shape[1]))
    else:
        source = {"voice": voice, "band": backing}.get(a.mode, backing + voice)
    loud = float(source.abs().max())
    if a.mode == "voice" and loud > 0:                          # 分離した歌の学習データに近い大きさで渡し、できた後で戻す
        source = source * (0.6 / loud)
    elif loud > 0.98:
        source = source * (0.98 / loud)

    with Lease():
        from loguru import logger
        logger.remove()
        from acestep.constants import DEFAULT_DIT_INSTRUCTION, TASK_INSTRUCTIONS
        from acestep.handler import AceStepHandler
        h = AceStepHandler()
        began = time.time()
        said, ok = h.initialize_service(str(ROOT / "ace-step"), f"acestep-v15-{a.model}", device="cuda")
        if not ok:
            raise SystemExit(said)
        h.disable_tqdm = True
        lyrics = "[Instrumental]" if a.mode in ("band", "layer") and not a.kana else tagged_lyrics(plan, a.kana, words.get("kana" if a.kana else "lyrics"), {int(k): v for k, v in (m.split("=", 1) for m in a.moods)})
        meta = {"bpm": round(plan["tempo"]), "timesignature": "4", "keyscale": plan["key_name"].replace("♭", "b"),
                "duration": n / SR}
        instruction, tasks, heard = DEFAULT_DIT_INSTRUCTION, ["text2music"], torch.zeros(1, 2, n)
        if a.mode == "cover":
            instruction, tasks, heard = TASK_INSTRUCTIONS["cover"], ["cover"], source[None]
        elif a.mode == "voice":
            instruction, tasks, heard = TASK_INSTRUCTIONS["lego"].format(TRACK_NAME=a.track), ["lego"], backing[None]
        elif a.mode == "band":
            instruction, tasks = TASK_INSTRUCTIONS["complete"].format(TRACK_CLASSES="KEYBOARD | STRINGS | BASS | DRUMS | PERCUSSION | SYNTH"), ["complete"]
            heard = (sung * (0.6 / max(1e-6, float(sung.abs().max()))))[None]
        elif a.mode == "layer":
            both = backing + sung
            instruction, tasks, heard = TASK_INSTRUCTIONS["lego"].format(TRACK_NAME=a.track), ["lego"], (both * min(1.0, 0.98 / float(both.abs().max())))[None]
        refer = [[load_audio(a.like)]] if a.like else None
        with torch.inference_mode():
            batch = h._prepare_batch(captions=[a.caption], lyrics=[lyrics], keys=["x"], target_wavs=heard, refer_audios=refer,
                                     metas=[meta], vocal_languages=["ja"], instructions=[instruction], task_types=tasks)
            (_, _, src, _, text, text_mask, lyric, lyric_mask, _, refer_h, refer_mask, chunk, _, covers, _, _, hints, _, _, _
             ) = h.preprocess_batch(batch)
            silence = h.silence_latent
            if silence.shape[1] < src.shape[1]:
                silence = silence.repeat(1, src.shape[1] // silence.shape[1] + 1, 1)
            silence = silence[:, :src.shape[1]]
            ones = torch.ones(src.shape[:2], device=src.device, dtype=src.dtype)
            enc, enc_mask, context = h.model.prepare_condition(
                text_hidden_states=text, text_attention_mask=text_mask, lyric_hidden_states=lyric, lyric_attention_mask=lyric_mask,
                refer_audio_acoustic_hidden_states_packed=refer_h, refer_audio_order_mask=refer_mask, hidden_states=src,
                attention_mask=ones, silence_latent=silence, src_latents=src, chunk_masks=chunk, is_covers=covers,
                precomputed_lm_hints_25Hz=hints)
            clean = h._encode_audio_to_latents(source)[None][:, :src.shape[1]]
        print(f"{a.model} {a.mode}: 準備 {time.time() - began:.0f}s, 潜在 {tuple(clean.shape)}, 歌詞 {lyric.shape[1]} トークン", flush=True)

        for start in a.start:
            for guidance in (a.guidance if a.model == "base" else [1.0]):
                for seed in a.seeds:
                    t0 = time.time()
                    rest = start if a.rest is None else min(a.rest, start)
                    latents = sample(h.model, a.model, clean, enc, enc_mask, context, start, noise_levels(plan, clean.shape[1], start, rest),
                                     a.steps, a.shift, guidance, seed)
                    with torch.inference_mode():
                        wav = h.tiled_decode(latents.transpose(1, 2).to(h.vae.dtype)).float().cpu()[0]
                    name = f"{a.mode}_{a.model}_{a.voice}_t{start:.2f}" + (f"_r{rest:.2f}" if rest != start else "") + (
                        f"_g{guidance:g}" if a.model == "base" else "") + f"_s{seed}{'_' + a.tag if a.tag else ''}"
                    into = out / name
                    into.mkdir(exist_ok=True)
                    peak = float(wav.abs().max())
                    wav = wav * (loud / 0.6) if a.mode == "voice" else wav / max(1.0, peak / 0.98)
                    sf.write(into / "render.wav", np.asarray(wav.T), SR, subtype="PCM_24")
                    job = {k: (str(v) if isinstance(v, Path) else v) for k, v in vars(a).items()}
                    (into / "job.json").write_text(json.dumps({**job, "start": start, "rest": rest, "guidance": guidance, "seed": seed,
                                                               "peak": round(peak, 3), "seconds": round(time.time() - t0, 1)},
                                                              ensure_ascii=False, indent=1), encoding="utf-8")
                    print(f"{name}: {time.time() - t0:.0f}s, ピーク {peak:.2f}, GPU 最大 {torch.cuda.max_memory_allocated() / 2**30:.1f} GB", flush=True)


def sample(model, kind: str, clean, enc, enc_mask, context, start: float, levels, steps: int, shift: float, guidance: float, seed: int):
    """clean に start までノイズを混ぜ、0 まで戻す。levels[フレーム] < start の所は、その時刻になるまで元の音に縛る。"""
    import torch
    from transformers.cache_utils import DynamicCache, EncoderDecoderCache
    device, dtype = clean.device, clean.dtype                   # 途中の計算は float32、モデルへ渡すときだけ bf16
    clean = clean.float()
    gen = torch.Generator(device=device).manual_seed(seed)
    noise = torch.randn(clean.shape, generator=gen, device=device)
    level = torch.tensor(levels, device=device, dtype=torch.float32)[None, :, None]
    if kind == "turbo":
        times = [t for t in TURBO if t <= start + 1e-6] or [TURBO[-1]]
    else:                                                       # shift をかけた時刻で start になる所から始める
        u = start / (shift - (shift - 1) * start)
        times = [shift * x / (1 + (shift - 1) * x) for x in torch.linspace(u, 0, steps + 1).tolist()][:-1]
    guided = kind == "base" and guidance > 1.0
    if guided:
        import importlib
        module = importlib.import_module(type(model).__module__)
        momentum = module.MomentumBuffer()
        enc = torch.cat([enc, model.null_condition_emb.expand_as(enc)])
        enc_mask, context = torch.cat([enc_mask] * 2), torch.cat([context] * 2)
    bsz = context.shape[0]
    mask = torch.ones(bsz, clean.shape[1], device=device, dtype=dtype)
    cache = EncoderDecoderCache(DynamicCache(), DynamicCache())
    held = lambda x, t: torch.where(level < t - 1e-4, t * noise + (1 - t) * clean, x)  # noqa: E731
    with torch.inference_mode():
        x = times[0] * noise + (1 - times[0]) * clean
        for k, t in enumerate(times):
            x = held(x, t)
            now = torch.full((bsz,), t, device=device, dtype=dtype)
            given = torch.cat([x, x]) if guided else x
            got = model.decoder(hidden_states=given.to(dtype), timestep=now, timestep_r=now, attention_mask=mask, encoder_hidden_states=enc,
                                encoder_attention_mask=enc_mask, context_latents=context, use_cache=True, past_key_values=cache)
            v, cache = got[0].float(), got[1]
            if guided:
                yes, no = v.chunk(2)
                v = module.apg_forward(pred_cond=yes, pred_uncond=no, guidance_scale=guidance, momentum_buffer=momentum, dims=[1])
            after = times[k + 1] if k + 1 < len(times) else 0.0
            x = x - v * (t - after)
    return x.to(dtype)


if __name__ == "__main__":
    main()
