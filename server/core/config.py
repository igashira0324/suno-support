import sys
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    # API Keys
    gemini_api_key: str | None = None
    openai_api_key: str | None = None
    acestep_api_key: str | None = None
    minimax_api_key: str | None = None
    google_custom_search_api_key: str | None = None
    google_custom_search_cx: str | None = None
    tavily_api_key: str | None = None

    # Server Settings
    # 127.0.0.1: only this PC can reach the backend. It has no login, and it reads and writes files and starts
    # programs; the UI itself calls http://localhost:8100, so other devices could not use it anyway.
    backend_host: str = "127.0.0.1"
    backend_port: int = 8100
    frontend_origin: str = "http://localhost:3300"

    # YuE2 (official m-a-p/YuE2 runtime; lives in its own venvs under yue2_kit_dir)
    # budget/offload/quantization map 1:1 onto the `yue2` CLI flags. The official
    # requirement is a 24 GiB BF16 GPU; on smaller cards lower the budget and
    # offload the AR model to CPU between stages. fp8 needs compute capability 8.9+.
    yue2_budget_gib: float = 12.0
    yue2_offload_ar: bool = True
    yue2_quantization: str = "none"      # none | fp8 (fp8 requires compute >= 8.9)
    # torch | torch-eager | vllm. On Windows the default MUST stay torch-eager:
    # the CUDA-graph path (backend=torch) auto-selects flash attention whenever
    # torch.ops.aten._flash_attention_forward exists, but Windows torch wheels are
    # built without the kernel, so generation dies with
    # "USE_FLASH_ATTENTION was not enabled for build". torch-eager skips CUDA
    # graphs and uses SDPA, which those wheels do support. vllm is Linux-only.
    yue2_backend: str = "torch-eager" if sys.platform == "win32" else "torch"
    yue2_offline: bool = True            # weights are pre-downloaded by scripts/setup_yue2.py
    yue2_sheetsage_max_seconds: float = 300.0

    # Vocal stem separation (server/separation.py): a key of separation.VOCAL_MODEL_CHAIN.
    # Mel-Band RoFormer scores about 2 dB higher vocal SDR than htdemucs_ft with less bleed;
    # the chain falls back (... -> htdemucs_ft) when a model cannot be downloaded or run.
    vocal_separator_model: str = "roformer_kim_ft2_bleedless"
    separator_model_dir: Path | None = None   # None = audio-separator's default (/tmp/audio-separator-models)
    # fp16 autocast for the RoFormer models: measured 2x faster on an RTX 3060 (75 s file: 81 s -> 42 s)
    # with the stem unchanged (70.9 dB SNR against fp32). Turn off if a GPU produces artifacts.
    separator_autocast: bool = True
    # RoFormer (MDXC) chunk overlap. Model default is 8. Measured 2026-11-15 on a 40 s singing mix:
    # overlap 4 = 1.9x faster (13.4 -> 7.2 s), vocal stem 41 dB SNR against overlap 8. 0 = model default.
    separator_overlap: int = 4
    # Overlay mixes never use a limiter; when a mix would clip it is turned down uniformly so
    # that its 4x-oversampled true peak stays under this ceiling (dBTP). See server/mix_utils.py.
    mix_true_peak_ceiling_db: float = -1.0

    # Paths
    server_dir: Path = Path(__file__).resolve().parents[1]
    project_dir: Path = server_dir.parent

    upload_dir: Path = project_dir / "uploads"
    output_dir: Path = project_dir / "outputs"
    yue2_kit_dir: Path = project_dir / "yue2"

    # DiffSinger (Vocal Studio: score-faithful singing synthesis). An OpenUtau-format ONNX
    # voicebank run directly through onnxruntime on CPU; see server/diffsinger_engine.py.
    # range_low/high is the voicebank's comfortable range in MIDI notes (Koshirazu: C4-C5);
    # melodies are moved by octaves to fit it.
    diffsinger_voicebank_dir: Path = project_dir / "diffsinger" / "DiffSinger_koshirazu_v1.0" / "koshirazu_v1.0"
    diffsinger_vocoder_path: Path = (project_dir / "diffsinger" / "voicebanks" / "vocoder" / "oudep_extracted"
                                     / "nsf_hifigan_44.1k_hop512_128bin_2024.02.onnx")
    diffsinger_voice_name: str = "コシラズ"   # shown in the UI; the voicebank's terms ask for a credit
    diffsinger_range_low: int = 60
    diffsinger_range_high: int = 74
    # How freely the voice moves around the written pitch (0 = dead straight, 1 = the model's full
    # expression). Above 0.8 the voice starts singing wrong notes; see DEFAULT_EXPRESSIVENESS in
    # server/diffsinger_engine.py for the measurements. Set DIFFSINGER_EXPRESSIVENESS in .env to tune.
    diffsinger_expressiveness: float = 0.8
    # SheetSage2 reports beats and note onsets slightly before the audio's actual attacks
    # (measured 2026-10-08 on two tracks at 110 and 158 BPM, time-domain spectral flux checked
    # against synthetic bursts: attacks arrive 8-26 ms after the reported times). Vocal Studio
    # sings on those times, so it shifts them by this much; a vowel that lands a few ms late is
    # harmless, one that lands early sounds rushed. Set SVS_TIMING_OFFSET_MS in .env to tune.
    svs_timing_offset_ms: float = 15.0
    
    # Specific Output Dirs
    separation_dir: Path = output_dir / "separated"
    minimax_output_dir: Path = output_dir / "minimax"

    model_config = SettingsConfigDict(
        env_file=str(Path(__file__).resolve().parents[2] / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    def create_directories(self):
        """Ensure all required directories exist."""
        for path in [self.upload_dir, self.output_dir, self.separation_dir, self.minimax_output_dir]:
            path.mkdir(parents=True, exist_ok=True)

settings = Settings()
# Initialize directories on import
settings.create_directories()
