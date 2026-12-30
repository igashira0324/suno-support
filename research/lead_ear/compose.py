"""教材の伴奏にする歌入りの曲を、この PC の ACE-Step 1.5 (MIT) でたくさん作る (ace-step/.venv、GPU、1 曲 20 秒くらい)。

  compose.py <曲の数> [--from 番号]             歌入り。<置き場所>/songs/00000.flac。このあと overlay.py split → read → mix で、歌を抜いて、歌の旋律を楽器で弾いた教材にする
  compose.py <曲の数> --played [--from 番号]    歌の無い曲 (楽器が旋律を弾く)。<置き場所>/played/00000.npy (24 kHz、モノラル)。このあと noisy.py read → find → mix で、まぎらわしい音を足した教材にする

歌詞は ACE-Step に付いてくる例文 (ace-step/examples、MIT)。曲調は、例文のものと、歌付与で扱うことの多いもの (STYLES) を半分ずつ。歌の無い曲は PLAYED。"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
STORE = Path("F:/AItool-cache/lead_ear")
sys.path[:0] = [str(ROOT / "ace-step"), str(ROOT / "research/vocal_add_v3"), str(ROOT / "research/vocal_add_v4")]

STYLES = (  # (説明, 速さの範囲)
    ("An uplifting progressive house track with wide supersaw leads, four-on-the-floor kick, strong sidechain pumping, plucked synth arpeggios and a soaring female lead vocal", (124, 130)),
    ("A bright melodic dubstep and future bass song with huge detuned chords, vocal chops, sidechained pads, punchy drums and an emotional female vocal", (140, 160)),
    ("An energetic trance anthem with rolling bass, gated arpeggios, big saw stabs and a clear female vocal melody", (134, 142)),
    ("A happy hardcore dance track with fast kicks, bouncing synth plucks, bright saw leads and a cute female vocal", (160, 178)),
    ("A tropical house song with marimba plucks, soft kick, warm pads, sidechain compression and a gentle female vocal", (100, 116)),
    ("An epic orchestral RPG battle theme with fast strings ostinato, brass fanfares, choir, timpani, electric guitar and a powerful female lead vocal", (140, 180)),
    ("A symphonic metal song with double bass drums, distorted guitars, orchestral strings, church organ and an operatic female vocal", (150, 190)),
    ("A nostalgic fantasy game ballad with harp, flute, acoustic guitar, soft strings and a tender female vocal", (66, 96)),
    ("A celtic folk song with fiddle, tin whistle, bouzouki, hand drums and a clear female vocal", (90, 130)),
    ("A driving anime opening rock song with electric guitars, fast drums, piano runs, string lines and a passionate female vocal", (150, 190)),
    ("An emotional J-pop piano ballad with strings, soft drums and an expressive female lead vocal", (68, 92)),
    ("A city pop song with electric piano, slap bass, clean guitar, brass hits and a smooth female vocal", (96, 116)),
    ("A chiptune pop song with square wave arpeggios, pulse bass, noise drums and a bright female vocal", (130, 170)),
    ("A jazz fusion song with electric piano, saxophone fills, funky bass, tight drums and a female vocal", (100, 140)),
    ("A cinematic synthwave song with analog arpeggios, gated drums, wide pads and a dreamy female vocal", (90, 118)),
    ("A dramatic gothic waltz-like pop song in four with harpsichord, strings, pipe organ, music box and a dark female vocal", (100, 140)),
    ("An acoustic pop song with fingerpicked guitar, cajon, ukulele, soft piano and a warm male vocal", (84, 120)),
    ("A hard rock song with overdriven guitar riffs, organ, driving bass and a strong male vocal", (120, 160)),
    ("A drum and bass song with fast breakbeats, deep sub bass, airy pads, piano chords and an ethereal female vocal", (170, 178)),
    ("A eurobeat song with fast synth brass riffs, octave bass, claps and an energetic female vocal", (150, 160)),
)
PLAYED = (
    ("An uplifting progressive house instrumental with a wide supersaw lead melody, four-on-the-floor kick, strong sidechain pumping, plucked arpeggios and warm pads", (124, 130)),
    ("A bright future bass instrumental with a catchy synth lead melody, huge detuned chords, sidechained pads, vocal chops and punchy drums", (140, 160)),
    ("An energetic trance instrumental with a soaring saw lead melody, rolling bass, gated arpeggios and big risers", (134, 142)),
    ("A happy electro house instrumental with a bouncy square lead melody, offbeat bass, claps and fast plucks", (124, 134)),
    ("A melodic dubstep instrumental with an emotional synth lead, growling bass, half-time drums and piano chords", (140, 150)),
    ("A fast orchestral RPG boss battle theme, brass melody over fast strings ostinato, timpani, electric guitar riffs and choir stabs", (150, 185)),
    ("A heroic fantasy adventure theme with a trumpet and violin melody, marching snare, horns and running strings", (110, 150)),
    ("A nostalgic game town theme with a flute melody, harp arpeggios, acoustic guitar and soft strings", (76, 108)),
    ("A melancholic fantasy field theme with an oboe melody, piano broken chords, strings and light percussion", (70, 100)),
    ("A symphonic metal game battle instrumental with a violin and electric guitar lead melody, double bass drums, church organ and strings", (150, 190)),
    ("A driving hard rock instrumental with a singing electric guitar lead melody, overdriven riffs, organ and fast drums", (130, 180)),
    ("A celtic instrumental with a fiddle and tin whistle melody, bouzouki, bodhran and accordion", (100, 140)),
    ("A solo piano instrumental with a clear lyrical right hand melody and flowing left hand arpeggios", (66, 120)),
    ("An emotional piano and strings instrumental, piano melody over sustained strings and soft drums", (66, 96)),
    ("A jazz fusion instrumental with an alto saxophone melody, electric piano comping, slap bass and tight drums", (110, 150)),
    ("An 80s fusion rock instrumental with a wind synthesizer lead melody, bright electric piano, funky guitar and driving drums", (130, 160)),
    ("A chiptune instrumental with a square wave lead melody, fast arpeggios, triangle bass and noise drums", (130, 175)),
    ("A synthwave instrumental with an analog lead melody, pulsing sixteenth bass, gated drums and wide pads", (90, 120)),
    ("A eurobeat instrumental with a fast synth brass lead riff, octave bass, claps and electric guitar", (150, 160)),
    ("A tropical house instrumental with a marimba and flute-like synth lead melody, soft kick and warm sidechained chords", (100, 116)),
    ("A drum and bass instrumental with an airy synth lead melody, fast breakbeats, deep sub bass and piano chords", (170, 178)),
    ("A cinematic epic instrumental with a cello and horn melody, taiko drums, string ostinato and choir", (80, 120)),
    ("A gothic game instrumental with a harpsichord and violin melody, pipe organ chords and driving drums", (120, 160)),
    ("A bossa nova instrumental with a nylon guitar melody, soft electric piano, shaker and upright bass", (100, 136)),
)
KEYS = tuple(f"{n} {m}" for n in ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B") for m in ("major", "minor"))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("count", type=int)
    ap.add_argument("--from", dest="first", type=int, default=0)
    ap.add_argument("--played", action="store_true", help="歌の無い曲を作る")
    ap.add_argument("--into", default="", help="置き場所の名前。unseen = 学習に使わず、確かめるだけの曲")
    args = ap.parse_args()
    import soundfile as sf
    import torch
    from gpu_turn import Lease
    from loguru import logger
    from scipy.signal import resample_poly
    logger.remove()
    rows = [json.loads(f.read_text(encoding="utf-8")) for f in sorted((ROOT / "ace-step/examples/text2music").glob("*.json"))]
    rows = [r for r in rows if str(r.get("timesignature")) == "4" and len(r["lyrics"]) > 200]
    out = STORE / (args.into or ("played" if args.played else "songs"))
    out.mkdir(parents=True, exist_ok=True)
    with Lease(purpose="採譜の学習 (lead_ear)"):
        from acestep.handler import AceStepHandler
        h = AceStepHandler()
        said, ok = h.initialize_service(str(ROOT / "ace-step"), "acestep-v15-turbo", device="cuda")
        if not ok:
            raise SystemExit(said)
        from dit_speed import speed_up
        speed_up(h.model.decoder)
        began = time.time()
        for n in range(args.first, args.first + args.count):
            path = out / (f"{n:05d}.npy" if args.played else f"{n:05d}.flac")
            if path.exists():
                continue
            rng = np.random.default_rng((777000 if args.played else 5150) + n)
            row = {"lyrics": "[Instrumental]", "duration": int(rng.integers(130, 211)), "language": "unknown"} if args.played else rows[int(rng.integers(len(rows)))]
            text, (low, high) = PLAYED[n % len(PLAYED)] if args.played else STYLES[n // 2 % len(STYLES)] if n % 2 else (row["caption"], (80, 150))
            bpm, key = int(rng.integers(low, high + 1)), str(rng.choice(KEYS))
            seconds = float(np.clip(float(row["duration"]), 120, 230))
            torch.cuda.empty_cache()
            made = h.generate_music(captions=text, lyrics=row["lyrics"], bpm=bpm, key_scale=key, time_signature="4", vocal_language=row["language"], inference_steps=8,
                                    use_random_seed=False, seed=int(rng.integers(1 << 30)), audio_duration=seconds, batch_size=1, shift=3.0)
            if not made.get("success") or not made.get("audios"):
                print(f"{n}: 作れませんでした {str(made.get('error') or made.get('status_message'))[:160]}", flush=True)
                continue
            wave = made["audios"][0]["tensor"].float().cpu().numpy()
            part = path.with_suffix(".part" + path.suffix)
            if args.played:
                np.save(part, (np.clip(resample_poly(wave.mean(0), 1, 2), -1, 1) * 32767).astype(np.int16))
            else:
                sf.write(str(part), np.clip(wave.T, -1, 1), 48000, format="FLAC", subtype="PCM_16")
            part.replace(path)
            path.with_suffix(".json").write_text(json.dumps({"caption": text, "bpm": bpm, "key": key, "language": row["language"], "seconds": seconds}, ensure_ascii=False), encoding="utf-8")
            if n % 10 == 9 or n == args.first:
                print(f"{n + 1 - args.first}/{args.count} {time.time() - began:.0f} 秒、GPU 最大 {torch.cuda.max_memory_allocated() / 2 ** 30:.1f} GB", flush=True)


if __name__ == "__main__":
    main()
