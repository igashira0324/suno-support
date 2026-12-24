import requests
import json
import logging

logger = logging.getLogger("SunoArchitect.AceStep")

ACESTEP_API_URL = "http://127.0.0.1:8101"
TIMEOUT = (3, 30)      # seconds to connect / to wait for an answer. Jobs are queued, so answers come at once.

# audio_cover_strength: the share of the steps in which the model hears the source. The rest runs without it,
# which is what a looser cover wants and nobody else: a repaint on turbo at 0.8 also changed what should have
# stayed (likeness to the original around the range 0.70 / 0.78, at 1.0 it is 0.91 / 0.93; 3 seeds, 2026-12-24).
WHOLE_SOURCE = 1.0

def _repaint_range(kwargs):
    """Start / end of the part to generate, in seconds. The API model sends None for "not given"."""
    start, end = kwargs.get("repainting_start"), kwargs.get("repainting_end")
    return {"repainting_start": 0.0 if start is None else start, "repainting_end": -1 if end is None else end}

def release_task(prompt, lyrics, **kwargs):
    """
    Release a music generation task to ACE-Step API.
    """
    url = f"{ACESTEP_API_URL}/release_task"
    payload = {
        "prompt": prompt,
        "lyrics": lyrics,
        "thinking": kwargs.get("thinking", False),
        "inference_steps": kwargs.get("inference_steps", 8),
        "batch_size": kwargs.get("batch_size", 1),
        "audio_duration": kwargs.get("audio_duration", -1),
        "vocal_language": kwargs.get("vocal_language", "en"),
        "model": kwargs.get("model", "acestep-v15-turbo"),
        "seed": kwargs.get("seed", -1),
        "task_type": kwargs.get("task_type", "text2music"),
        "shift": kwargs.get("shift", 1.0),
        "infer_method": kwargs.get("infer_method", "ode"),
        "guidance_scale": kwargs.get("guidance_scale", 7.0),
    }

    # ACE-Step draws a random seed unless use_random_seed is False, so a requested seed
    # only takes effect when both are sent.
    try:
        if int(payload["seed"]) >= 0:
            payload["use_random_seed"] = False
    except (TypeError, ValueError):
        pass
    if kwargs.get("audio_format"):
        payload["audio_format"] = kwargs["audio_format"]

    # Optional musical metadata locks (injected into the LM plan via constrained decoding)
    if kwargs.get("bpm"):
        try:
            payload["bpm"] = int(round(float(kwargs["bpm"])))
        except (TypeError, ValueError):
            pass
    if kwargs.get("key_scale"):
        payload["key_scale"] = str(kwargs["key_scale"])
    if kwargs.get("time_signature"):
        payload["time_signature"] = str(kwargs["time_signature"])

    # Handle optional sampling mode
    if kwargs.get("sample_mode"):
        payload["sample_mode"] = True
        payload["sample_query"] = kwargs.get("sample_query", prompt)

    # Remove duration if Auto (-1 or 0)
    if payload.get("audio_duration", -1) <= 0:
        del payload["audio_duration"]

    # Handle Cover mode parameters
    if kwargs.get("task_type") == "cover":
        src_audio = kwargs.get("src_audio_path")
        if src_audio:
            payload["src_audio_path"] = src_audio
        payload["audio_cover_strength"] = kwargs.get("audio_cover_strength", 0.8)
        
        # Audio Directed Generation (ADG)
        if kwargs.get("use_adg"):
            payload["use_adg"] = True
            ref_audio = kwargs.get("reference_audio_path")
            if ref_audio:
                payload["reference_audio_path"] = ref_audio

    # Handle Lego mode parameters
    if kwargs.get("task_type") == "lego":
        src_audio = kwargs.get("src_audio_path")
        if src_audio:
            payload["src_audio_path"] = src_audio
        track_name = kwargs.get("track_name") or "vocals"
        payload["instruction"] = f"Generate the {track_name.upper()} track based on the audio context:"
        payload.update(_repaint_range(kwargs))
        payload["audio_cover_strength"] = WHOLE_SOURCE
        payload["instrumental"] = False
        # Timbre reference: sections of one song are generated separately and each seed sings
        # with another voice; a vocal stem passed here keeps the voice the same (speaker
        # similarity between sections 0.83 -> 0.97, measured 2026-11-15).
        if kwargs.get("reference_audio_path"):
            payload["reference_audio_path"] = str(kwargs["reference_audio_path"])
        # thinking=True: 5Hz LM plans the mix and its codes steer generation (creative, but the
        # DiT then covers the LM plan instead of listening to the source audio).
        # thinking=False: DiT conditions directly on the source audio (official lego behavior;
        # generated track stays aligned with the source in rhythm and harmony).
        payload["thinking"] = bool(kwargs.get("thinking", True))
        if not payload["thinking"]:
            # DiT-direct lego: keep the LM from rewriting the caption or the language. The caption
            # describes the track to add, and an LM that cannot hear the source would replace it
            # with a description of a whole song.
            payload["use_cot_caption"] = False
            payload["use_cot_language"] = False

    # Handle Complete mode parameters (base model only): add coordinated accompaniment
    # to a single input track (e.g. vocals -> full song).
    if kwargs.get("task_type") == "complete":
        src_audio = kwargs.get("src_audio_path")
        if src_audio:
            payload["src_audio_path"] = src_audio
        track_classes = kwargs.get("complete_track_classes")
        if track_classes:
            classes_str = " | ".join(t.upper() for t in track_classes)
            payload["instruction"] = f"Complete the input track with {classes_str}:"
        else:
            payload["instruction"] = "Complete the input track:"
        # DiT-direct: the model must hear the source to build coordinated accompaniment
        # (thinking=True would make it cover the LM's blind plan instead).
        payload["thinking"] = bool(kwargs.get("thinking", False))
        payload["audio_cover_strength"] = WHOLE_SOURCE

    # Log a truncated version for cleanliness
    log_payload = payload.copy()
    if len(log_payload.get("lyrics", "")) > 100:
        log_payload["lyrics"] = log_payload["lyrics"][:100] + "..."
    if len(log_payload.get("prompt", "")) > 100:
        log_payload["prompt"] = log_payload["prompt"][:100] + "..."
    
    logger.info(f"Releasing task to ACE-Step: {json.dumps(log_payload, indent=2)}")

    # Handle Repaint mode parameters
    if kwargs.get("task_type") == "repaint":
        src_audio = kwargs.get("src_audio_path")
        if src_audio:
            payload["src_audio_path"] = src_audio
        payload.update(_repaint_range(kwargs))
        payload["audio_cover_strength"] = WHOLE_SOURCE
        
        # Audio Directed Generation (ADG) for repaint
        if kwargs.get("use_adg"):
            payload["use_adg"] = True
            ref_audio = kwargs.get("reference_audio_path")
            if ref_audio:
                payload["reference_audio_path"] = ref_audio

    try:
        response = requests.post(url, json=payload, timeout=TIMEOUT)
        response.raise_for_status()
        return response.json()
    except requests.exceptions.ReadTimeout:
        error_msg = f"ACE-Step が {TIMEOUT[1]} 秒たっても応答しません。少し待ってからもう一度試してください。"
        logger.warning(error_msg)
        return {"code": 504, "error": error_msg}
    except requests.exceptions.ConnectionError:
        # The port opens only after the models are loaded, so "still loading" and "never started" look the same here.
        error_msg = ("ACE-Step に接続できません。起動してから 1〜2 分は、モデルの読み込みで待ちます。"
                     "起動していない場合は run.bat（歌付与などは run_base.bat）を開いてください。")
        logger.warning(error_msg)
        return {"code": 503, "error": error_msg}
    except Exception as e:
        logger.error(f"Failed to release task: {e}")
        return {"code": 500, "error": str(e)}

def loaded_models():
    """Names of the DiT models the ACE-Step server has in memory, or None when it cannot be asked.

    A request for a model that is not loaded is not refused: ACE-Step runs it on whatever it has. run.bat
    loads turbo only, and turbo does not know the lego / complete / extract tasks.
    """
    try:
        response = requests.get(f"{ACESTEP_API_URL}/v1/models", timeout=3)
        response.raise_for_status()
        data = response.json()
        data = data.get("data", data)
        if isinstance(data, list):      # the route that answers first: {"data": [{"id": "acestep/acestep-v15-turbo", ...}]}
            return [str(m["id"]).rsplit("/", 1)[-1] for m in data if m.get("id")]
        return [m["name"] for m in data.get("models") or [] if m.get("name")]
    except Exception as e:  # noqa: BLE001 - not being able to ask must not block a generation
        logger.info(f"Could not list the loaded ACE-Step models: {e}")
        return None

def active_jobs():
    """How many jobs the ACE-Step server has queued or running. 0 when the server is not there."""
    try:
        response = requests.get(f"{ACESTEP_API_URL}/v1/stats", timeout=(3, 5))
        response.raise_for_status()
        body = response.json()
        jobs = (body.get("data") or body).get("jobs") or {}
        return int(jobs.get("queued") or 0) + int(jobs.get("running") or 0)
    except requests.exceptions.ReadTimeout:
        return 1            # there, but too busy to answer
    except Exception:  # noqa: BLE001 - closed port, or an answer in another form
        return 0

def query_result(task_id):
    """
    Query the result of a task.
    """
    url = f"{ACESTEP_API_URL}/query_result"
    payload = {"task_id_list": [task_id]}
    
    try:
        response = requests.post(url, json=payload, timeout=TIMEOUT)
        
        logger.info(f"ACE-Step query_result status_code={response.status_code}, body={response.text[:2000]}")
        
        # Handle 404 (Task not found yet) as Processing (Status 0)
        if response.status_code == 404:
            return {"status": 0, "error": None}
            
        response.raise_for_status()
        data = response.json()
        if data.get("code") == 200 and data.get("data") and len(data["data"]) > 0:
            task_info = data["data"][0]
            # Result field is a JSON string (parse for any status: running tasks carry
            # progress/stage nested inside result[0])
            res_val = task_info.get("result")
            if res_val and isinstance(res_val, str):
                try:
                    task_info["result"] = json.loads(res_val)
                except Exception as e:
                    if task_info.get("status") == 1:
                        logger.error(f"Failed to parse result JSON string: {e}")
            # Surface nested progress/stage (present while the job is running)
            parsed = task_info.get("result")
            if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
                if task_info.get("progress") is None and "progress" in parsed[0]:
                    task_info["progress"] = parsed[0].get("progress")
                if task_info.get("stage") is None and "stage" in parsed[0]:
                    task_info["stage"] = parsed[0].get("stage")
            return task_info
        return {"status": 2, "error": f"Invalid API response: {data.get('code')}"}
    except requests.exceptions.ReadTimeout:
        # Busy generating: the job is still running. Callers have their own overall deadline.
        return {"status": 0, "error": None}
    except requests.exceptions.ConnectionError:
        return {"status": 2, "error": "Connection failed: ACE-Step API Server (8101) is unreachable."}
    except Exception as e:
        logger.error(f"Failed to query result: {e}")
        return {"status": 2, "error": str(e)}

def failure_reason(task_info):
    """Why a job failed, for the user. ACE-Step leaves the reason out of the result of a failed job; the last line
    of its log is returned next to it (progress_text), and that is usually the error."""
    if task_info.get("error"):
        return str(task_info["error"])
    parsed = task_info.get("result")
    if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict) and parsed[0].get("error"):
        return str(parsed[0]["error"])
    last = str(task_info.get("progress_text") or "").strip()
    return "ACE-Step の生成に失敗しました。" + (f"（ログの最後: {last[:300]}）" if last else "")

def get_audio_url(path):
    """
    Get the web URL for an audio file.
    """
    return f"{ACESTEP_API_URL}/v1/audio?path={path}"
