"""物差しにする曲を、同じ分離器で歌と伴奏に分ける (GPU)。split_refs.py 出力フォルダ 名前=曲のファイル …"""
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "vocal_add_v3"), str(HERE.parents[2] / "server")]

if __name__ == "__main__":
    import librosa
    import soundfile as sf
    from f0_track import track
    from flash_song import Lease
    from separation import keep_loaded, split_song
    out, began = Path(sys.argv[1]), time.time()
    with Lease(patience=1800), keep_loaded():
        for spec in sys.argv[2:]:
            name, path = spec.split("=", 1)
            into = out / name
            into.mkdir(parents=True, exist_ok=True)
            if not (into / "music.wav").exists():
                y, sr = librosa.load(path, sr=48000, mono=False)
                sf.write(str(into / "music.wav"), y.T, sr, subtype="PCM_24")
            if not (into / "instrumental.wav").exists():
                split_song(into / "music.wav", into)
            track(into / "vocals.wav")
            print(f"{name}: {time.time() - began:.0f}s", flush=True)
