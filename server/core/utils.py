import asyncio
import hashlib
import os
import uuid
import re
import requests
import subprocess
import sys
import shutil
import urllib.parse
from pathlib import Path
from .config import settings

def _resolve_within(base: Path, relative: str) -> Path:
    """Resolve `relative` under `base`, refusing '..' escapes out of the base dir."""
    base_resolved = base.resolve()
    candidate = (base_resolved / relative).resolve()
    if candidate != base_resolved and not str(candidate).startswith(str(base_resolved) + os.sep):
        raise ValueError(f"Path escapes {base_resolved}: {relative}")
    return candidate


def resolve_web_path(web_path: str) -> Path:
    if not web_path: return Path("")

    # 1. Handle ACE-STEP specific format: .../v1/audio?path=...
    # (absolute paths are trusted here: this is local inter-service plumbing)
    if "path=" in web_path:
        query = urllib.parse.urlparse(web_path).query
        params = urllib.parse.parse_qs(query)
        if "path" in params:
            file_path_str = urllib.parse.unquote(params["path"][0])
            return Path(file_path_str)

    # 2. Standard path handling: Strip full URLs to just the path portion. Results that can be made again under the
    # same name carry "?v=..." in their address (no file name on Windows has a "?").
    cleaned_path = re.sub(r'^https?://[^/]+', '', web_path).split("?", 1)[0]
    cleaned_path = urllib.parse.unquote(cleaned_path)

    if cleaned_path.startswith("/uploads/"):
        return _resolve_within(settings.upload_dir, cleaned_path.replace("/uploads/", "", 1))
    elif cleaned_path.startswith("/outputs/"):
        return _resolve_within(settings.output_dir, cleaned_path.replace("/outputs/", "", 1))
    else:
        # Fallback to project root or absolute path
        p = Path(cleaned_path)
        if p.is_absolute():
            return p
        return (settings.project_dir / cleaned_path.lstrip("/")).resolve()

def own_file(address: str) -> Path | None:
    """The file behind an address of this backend ("/outputs/…" or a full URL of it) or behind a path on this PC
    (an ACE-Step result that could not be copied to /outputs), or None for anything else."""
    if os.path.isabs(address) and os.path.isfile(address):
        return Path(address)
    if not address.startswith(("/outputs/", "/uploads/")):
        url = urllib.parse.urlparse(address)
        try:
            if url.hostname not in ("localhost", "127.0.0.1") or url.port != settings.backend_port:
                return None
        except ValueError:          # a port that is no number
            return None
    return resolve_web_path(address)


def put_in_place(source: Path, target: Path) -> None:
    """Make `source` the new `target`. Windows does not let a file be replaced while the browser is still reading it;
    its content is overwritten then."""
    try:
        os.replace(source, target)
    except PermissionError:
        shutil.copyfile(source, target)
        source.unlink(missing_ok=True)


def store_upload(source, folder: Path, ext: str, prefix: str = "") -> Path:
    """Save an uploaded file object under the hash of its content, so the same song sent again is not stored twice.

    Every generation uploads its source again: 246 files (1.85 GB) held 34 different ones (0.3 GB) on 2026-12-23.
    """
    digest = hashlib.sha256()
    folder.mkdir(parents=True, exist_ok=True)
    temp = folder / f"upload_{uuid.uuid4().hex}.part"
    try:
        with open(temp, "wb") as out:
            while chunk := source.read(1 << 20):
                digest.update(chunk)
                out.write(chunk)
        target = folder / f"{prefix}{digest.hexdigest()[:32]}{ext}"
        if not target.exists():
            temp.replace(target)
        return target
    finally:
        temp.unlink(missing_ok=True)


def audio_extension(filename: str | None, content_type: str | None) -> str:
    """The extension of an uploaded audio file: the one in its name, or a guess from its type."""
    ext = Path(filename or "").suffix.lower()
    if re.fullmatch(r"\.[a-z0-9]{1,8}", ext):
        return ext
    return ".wav" if "wav" in (content_type or "") else ".mp3"


DOWNLOAD_TIMEOUT_SECONDS = 900


async def download_audio_from_url(url: str, output_dir: Path) -> Path:
    """Fetch the audio of a web page (yt-dlp) or of a Suno song into output_dir. ValueError when it cannot be done."""
    url = (url or "").strip()
    # yt-dlp reads anything that starts with "-" as an option, and options can run programs.
    if not re.match(r"https?://[^/\s]", url, re.IGNORECASE):
        raise ValueError("http:// か https:// で始まる URL を指定してください。")
    return await asyncio.to_thread(_download_audio, url, output_dir)


def _download_audio(url: str, output_dir: Path) -> Path:
    file_id = str(uuid.uuid4())
    temp_dir = output_dir / f"ytdlp_temp_{file_id}"
    temp_dir.mkdir(parents=True, exist_ok=True)
    try:
        return _download_into(url, temp_dir, file_id, output_dir)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def _download_into(url: str, temp_dir: Path, file_id: str, output_dir: Path) -> Path:
    output_template = str(temp_dir / f"{file_id}.%(ext)s")

    suno_match = re.search(r'suno\.com/song/([0-9a-fA-F-]{36})', url)
    if suno_match:
        song_id = suno_match.group(1)
        direct_url = f"https://cdn1.suno.ai/{song_id}.mp3"
        target_file = temp_dir / f"{file_id}.mp3"
        response = requests.get(direct_url, stream=True, timeout=30)
        response.raise_for_status()
        with open(target_file, 'wb') as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)
    else:
        cmd = [sys.executable, "-m", "yt_dlp", "--no-playlist", "-x", "--audio-format", "mp3", "--audio-quality", "0", "-o", str(output_template), "--", url]
        try:
            subprocess.run(cmd, check=True, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=DOWNLOAD_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired as exc:
            raise ValueError(f"ダウンロードが {DOWNLOAD_TIMEOUT_SECONDS // 60} 分で終わりませんでした。") from exc
        except subprocess.CalledProcessError as exc:
            reasons = [line for line in (exc.stderr or "").splitlines() if line.startswith("ERROR:")]
            raise ValueError(f"ダウンロードできませんでした: {(reasons or ['理由は不明です'])[-1][:300]}") from exc

    downloaded_files = list(temp_dir.glob(f"{file_id}.*"))
    if not downloaded_files:
        raise ValueError("ダウンロードは終わりましたが、音声ファイルがありませんでした。")

    source_file = downloaded_files[0]
    final_path = output_dir / source_file.name
    shutil.move(str(source_file), str(final_path))
    return final_path
