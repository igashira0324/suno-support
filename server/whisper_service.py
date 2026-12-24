import logging
import os
import threading
import torch
from typing import Optional, Dict

logger = logging.getLogger("SunoArchitect.WhisperService")

class WhisperService:
    _instance = None

    def __init__(self):
        self.model = None
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        # One transcription at a time: the model keeps its decoding state in itself, and unload()
        # must not take it away from a transcription another thread is running.
        self._lock = threading.RLock()

    @classmethod
    def get_instance(cls):
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def _load_model(self):
        if self.model is None:
            try:
                import whisper
                # 'small' is a large quality jump over 'base' for sung Japanese lyrics;
                # override with WHISPER_MODEL=medium etc. if VRAM allows.
                model_name = os.getenv("WHISPER_MODEL", "small")
                logger.info(f"Loading Whisper model '{model_name}' on {self.device}...")
                self.model = whisper.load_model(model_name, device=self.device)
            except ImportError:
                logger.error("openai-whisper not installed. Please run: pip install openai-whisper")
                raise Exception("Whisper model not available")

    def transcribe(self, audio_path: str, language: Optional[str] = None) -> Dict:
        with self._lock:
            self._load_model()
            try:
                logger.info(f"Transcribing {audio_path}...")
                return self.model.transcribe(audio_path, language=language)
            except Exception as e:
                logger.error(f"Transcription failed: {e}")
                raise e

    def transcribe_words(self, audio_path: str, language: Optional[str] = None) -> Dict:
        """Word-level timestamps for aligning sung lyrics (server/vocal_align.py).

        condition_on_previous_text=False keeps Whisper from looping a hallucinated line over
        vocalise or silence; the caller still drops words placed beyond the file's end.
        """
        with self._lock:
            self._load_model()
            try:
                logger.info(f"Transcribing {audio_path} with word timestamps...")
                return self.model.transcribe(
                    audio_path, language=language, word_timestamps=True,
                    condition_on_previous_text=False, fp16=(self.device == "cuda"))
            except Exception as e:
                logger.error(f"Word-level transcription failed: {e}")
                raise e

    def unload(self) -> None:
        """Free the model (about 1 GB of VRAM for 'small') so a following YuE2 subprocess gets it back."""
        with self._lock:
            if self.model is None:
                return
            self.model = None
            import gc
            gc.collect()
            if self.device == "cuda":
                torch.cuda.empty_cache()

def get_whisper_service():
    return WhisperService.get_instance()
