import asyncio
import html
import os
import json
import logging
import requests
import re
import time
from pathlib import Path
from urllib.parse import quote
import google.generativeai as genai
from typing import Optional, List, Dict, Any
from core.config import settings

logger = logging.getLogger("SunoArchitect.GeminiService")

# Configure Gemini
if settings.gemini_api_key:
    genai.configure(api_key=settings.gemini_api_key)

def parse_gemini_json_text(text: str) -> dict:
    """
    Safely parse JSON from Gemini's response, handling markdown blocks and extra text.
    """
    if not text:
        raise ValueError("Gemini returned empty text")

    cleaned = text.strip()

    # Remove ```json ... ``` or ``` ... ``` code blocks
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?", "", cleaned, flags=re.IGNORECASE).strip()
        cleaned = re.sub(r"```$", "", cleaned).strip()

    # If extra text remains, extract only the first { to the last }
    start = cleaned.find("{")
    end = cleaned.rfind("}")

    if start != -1 and end != -1 and end > start:
        cleaned = cleaned[start:end + 1]

    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as e:
        logger.error(f"Failed to parse JSON: {e}. Cleaned text: {cleaned[:200]}...")
        raise

def normalize_suno_response(data: dict) -> dict:
    """
    Normalize Gemini response to the expected SunoResponse format for the frontend.
    Handles missing or differently named fields.
    """
    if not isinstance(data, dict):
        raise ValueError("Gemini response is not a JSON object")

    # 1. Normalize analysis
    analysis = (
        data.get("analysis")
        or data.get("分析")
        or data.get("description")
        or data.get("summary")
        or ""
    )

    # 2. Normalize title candidates
    title_candidates = (
        data.get("titleCandidates")
        or data.get("title_candidates")
        or data.get("titles")
        or data.get("generatedTitles")
        or []
    )

    # 3. Normalize style candidates
    style_candidates = (
        data.get("styleCandidates")
        or data.get("style_candidates")
        or data.get("styles")
        or []
    )

    # 4. Normalize generated selections
    generated_selections = (
        data.get("generatedSelections")
        or data.get("generated_selections")
        or data.get("selections")
        or []
    )

    # Fallback title/style from selections if candidates are empty
    if not title_candidates and isinstance(generated_selections, list):
        title_candidates = [
            item.get("title", "")
            for item in generated_selections
            if isinstance(item, dict) and item.get("title")
        ]

    if not style_candidates and isinstance(generated_selections, list):
        style_candidates = [
            item.get("style", "")
            for item in generated_selections
            if isinstance(item, dict) and item.get("style")
        ]

    # Ensure they are lists of strings
    if not isinstance(title_candidates, list):
        title_candidates = [str(title_candidates)]
    if not isinstance(style_candidates, list):
        style_candidates = [str(style_candidates)]

    title_candidates = [str(x) for x in title_candidates if x]
    style_candidates = [str(x) for x in style_candidates if x]

    # Defaults if still empty
    if not title_candidates:
        title_candidates = ["Untitled Song"]
    if not style_candidates:
        style_candidates = ["J-pop, emotional, cinematic"]

    def normalize_selection(item: dict | None, fallback_title: str, fallback_style: str) -> dict:
        if not isinstance(item, dict):
            item = {}
        return {
            "title": item.get("title") or fallback_title,
            "style": item.get("style") or fallback_style,
            "instrumental": bool(item.get("instrumental", False)),
            "content": item.get("content") or item.get("lyrics") or "",
            "comment": item.get("comment") or item.get("description") or "",
        }

    best_selection = data.get("bestSelection") or data.get("best_selection")
    alternative_selection = data.get("alternativeSelection") or data.get("alternative_selection")

    # Fallback selections from generated_selections list
    if not best_selection and generated_selections:
        best_selection = generated_selections[0]
    if not alternative_selection and len(generated_selections) >= 2:
        alternative_selection = generated_selections[1]

    # Only include titles that have actually been generated for
    generated_titles = (
        data.get("generatedTitles")
        or data.get("generated_titles")
        or []
    )
    if not isinstance(generated_titles, list):
        generated_titles = []

    normalized = {
        "analysis": str(analysis),
        "titleCandidates": title_candidates,
        "styleCandidates": style_candidates,
        "bestSelection": normalize_selection(
            best_selection,
            title_candidates[0],
            style_candidates[0],
        ),
        "alternativeSelection": normalize_selection(
            alternative_selection,
            title_candidates[1] if len(title_candidates) > 1 else title_candidates[0],
            style_candidates[1] if len(style_candidates) > 1 else style_candidates[0],
        ),
        "generatedSelections": generated_selections if isinstance(generated_selections, list) else [],
        "generatedTitles": generated_titles,
    }

    return normalized

# Tried in this order when the chosen model is gone or out of quota. The last one is Google's alias for
# the current Flash release, so the app keeps working when a numbered model is retired.
FALLBACK_MODELS = ("gemini-2.5-flash", "gemini-flash-latest")
REQUEST_TIMEOUT = 120       # seconds; a busy model otherwise keeps the UI waiting for ten minutes

# Names the app used to offer, and what they are called now.
RENAMED_MODELS = {
    "gemini-3-flash": "gemini-3-flash-preview",
    "gemini-3.1-pro": "gemini-3.1-pro-preview",
    "gemini-1.5-flash": "gemini-2.5-flash",
    "gemini-1.5-pro": "gemini-2.5-pro",
}


def normalize_model_name(model_name: Optional[str]) -> str:
    """The API name of the model chosen in the UI. A name the API does not know falls back while generating."""
    name = (model_name or "").strip()
    if not name.startswith("gemini-"):
        return FALLBACK_MODELS[0]
    return RENAMED_MODELS.get(name, name)


def mode_instruction(mode: Optional[str]) -> str:
    """歌あり / 歌なし の選択を指示にする。AUTO はモデルに任せる。"""
    mode = (mode or "").upper()
    if mode == "INSTRUMENTAL":
        return ("\n[生成モード] 歌なし（インスト）です。instrumental は true にし、content には歌詞を書かず、"
                "[Intro] [Drop] などの構成タグと楽器の指示だけを書いてください。\n")
    if mode == "VOCAL":
        return "\n[生成モード] 歌ありです。instrumental は false にし、content には歌詞を書いてください。\n"
    return ""

async def generate_content_with_fallback(
    model_name: str,
    prompt_parts: Any,
    generation_config: Optional[Dict] = None,
    system_instruction: Optional[str] = None,
    tools: Any = None
) -> Any:
    """Generates content; when the model is gone or out of quota, the FALLBACK_MODELS are tried in turn."""
    names = [model_name] + [name for name in FALLBACK_MODELS if name != model_name]
    for position, name in enumerate(names):
        try:
            model = genai.GenerativeModel(model_name=name, system_instruction=system_instruction)
            return await model.generate_content_async(prompt_parts, generation_config=generation_config, tools=tools,
                                                      request_options={"timeout": REQUEST_TIMEOUT})
        except Exception as e:
            error_msg = str(e).lower()
            another = any(keyword in error_msg for keyword in ["404", "not found", "not supported", "no longer available",
                                                               "permission_denied", "429", "quota", "503",
                                                               "overloaded", "deadline", "timed out"])
            if not another or position == len(names) - 1:
                raise
            logger.warning(f"Model {name} failed: {e}. Falling back to {names[position + 1]}.")

def ensure_gemini_configured():
    """Check if Gemini API key is configured."""
    if not settings.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured. Please set it in .env.")

SYSTEM_INSTRUCTION = """
あなたはSuno.aiのエキスパートであり、最新のモデル（v4.5以降）を熟知した音楽プロデューサーです。
現在、ユーザーはAPIクォータ制限に直面しています。効率的かつ高品質なプロンプトを作成してください。

## 重要: 出力言語に関する絶対的なルール
- **すべてのテキスト出力（analysis, comment, titleの日本語部分など）は、必ず「日本語」で記述してください。**
- **英語での解説や分析は禁止です。**
- ただし、スタイルプロンプト（style）や歌詞の英単語などは英語のままで構いません。

## 解析の優先順位
1. **提供されたURLのメタデータ（タイトル、アーティスト、説明文）を最優先で分析対象とします。**これらはAPIを使わずに取得できる情報です。
2. 検索エンジン（Google Search等）の使用は、ユーザーが明示的に許可した場合に限ります。URLがある場合は、そのURLから推測される情報を「正解」として扱ってください。

## 音楽解析とプロンプト生成のポイント（Suno & ACE-Step対応）
- 特定した楽曲の「ジャンル（例：Dark EDM, Phonk, J-Pop）」「BPM/テンポ感」「使用されている特徴的な楽器」「ボーカルの雰囲気」「全体的なムード」をメタデータから推測・分析してください。
- Suno v4.5（カンマ区切りのタグに強い）と、**ACE-Step v1.5（自然言語での詳細な情景描写に強い）**の両方の特性を活かしたプロンプトを作成してください。
- **ACE-Step v1.5向けのスタイルプロンプトは、単なるカンマ区切りではなく、完全な英語の文章（2〜3文）による詳細な楽曲描写（テンポ、楽器構成、ボーカル音質、ムードの文脈的説明）が非常に有効です。**（例："An energetic J-pop track driven by rapid piano arpeggios that create a constant sense of motion alongside a punchy electronic drum beat..."）

## 構成ルール
- [Intro], [Verse], [Chorus], [Bridge], [Drop], [Outro] などのメタタグを使用。
- 歌詞は元の世界観を尊重しつつ、独自のアレンジを加えてください（完全コピー禁止）。

## タイトル候補
- **「日本語タイトル / English Title」** の形式で出力してください。必ず日本語と英語を併記してください。

## JSON出力形式
必ず以下のキーを持つ有効なJSON形式で出力してください。
{
  "analysis": "楽曲の分析結果を日本語で記述",
  "titleCandidates": ["タイトル候補1", "タイトル候補2", ...],
  "styleCandidates": ["スタイル候補1", "スタイル候補2", ...],
  "bestSelection": {
    "title": "最適なタイトル",
    "style": "詳細なスタイルプロンプト",
    "instrumental": false,
    "content": "歌詞プロンプト",
    "comment": "制作上のアドバイス"
  },
  "alternativeSelection": {
    "title": "別のタイトル",
    "style": "別のアプローチのスタイルプロンプト",
    "instrumental": false,
    "content": "別の歌詞プロンプト",
    "comment": "制作上のアドバイス"
  }
}
"""

VIDEO_SUFFIXES = {".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v", ".mpeg", ".mpg", ".wmv", ".3gp"}
YOUTUBE_ID = re.compile(r"(?:youtu\.be/|[?&]v=|/(?:shorts|live|embed)/)([\w-]{11})")


def _upload_video(path: str) -> Any:
    """A video goes through Gemini's file store, because it is too large to send with the question."""
    video = genai.upload_file(path)
    deadline = time.monotonic() + 180
    while video.state.name == "PROCESSING" and time.monotonic() < deadline:
        time.sleep(1)
        video = genai.get_file(video.name)
    if video.state.name != "ACTIVE":
        raise RuntimeError("動画を読み込めませんでした。短くするか、MP4 にしてからもう一度試してください。")
    return video


async def _research(model_name: str, subject: str) -> str:
    """What Google finds about the music. A request of its own, because search and JSON output cannot be combined."""
    question = ("次の楽曲・アーティスト・題材について Google で調べ、音楽づくりの参考になる事実"
                "（ジャンル、テンポ、使われている楽器、歌声の特徴、曲の雰囲気、歌詞の主題）を日本語 8 行以内でまとめてください。"
                "見つからなかったことは「不明」と書き、推測で補わないでください。歌詞は引用しないでください。\n\n" + subject)
    search = genai.protos.Tool(google_search=genai.protos.Tool.GoogleSearch())
    try:
        return (await generate_content_with_fallback(model_name, question, tools=[search])).text.strip()
    except Exception as e:
        logger.warning(f"Google search failed, going on without it: {e}")
        return ""


OEMBED_PROVIDERS = [
    {"name": "YouTube", "patterns": ["youtube.com", "youtu.be"], "endpoint": lambda url: f"https://www.youtube.com/oembed?url={quote(url, safe='')}&format=json"},
    {"name": "Spotify", "patterns": ["spotify.com"], "endpoint": lambda url: f"https://open.spotify.com/oembed?url={quote(url, safe='')}"},
    {"name": "SoundCloud", "patterns": ["soundcloud.com"], "endpoint": lambda url: f"https://soundcloud.com/oembed?url={quote(url, safe='')}&format=json"},
    {"name": "TikTok", "patterns": ["tiktok.com"], "endpoint": lambda url: f"https://www.tiktok.com/oembed?url={quote(url, safe='')}"},
    {"name": "X", "patterns": ["//x.com/", "//www.x.com/", "twitter.com/"], "endpoint": lambda url: f"https://publish.twitter.com/oembed?omit_script=1&url={quote(url, safe='')}"},
]

def fetch_url_metadata(url: str) -> Optional[Dict[str, Any]]:
    if not url:
        return None

    if "suno.com" in url or "suno.ai" in url:
        try:
            # Internal call to suno analyze
            from routers.suno import analyze_suno_logic
            data = analyze_suno_logic(url)
            if data and not data.get("error"):
                return {
                    "title": data.get("title"),
                    "author": "Suno User",
                    "provider": "Suno",
                    "description": data.get("description")
                }
        except Exception as e:
            logger.error(f"Suno analysis failed: {e}")

    for provider in OEMBED_PROVIDERS:
        if any(pattern in url for pattern in provider["patterns"]):
            try:
                response = requests.get(provider["endpoint"](url), timeout=5)
                if response.ok:
                    data = response.json()
                    # X has no title; its embed code holds the text of the post.
                    title = data.get("title") or html.unescape(re.sub(r"<[^>]+>", " ", data.get("html") or "")).strip()
                    return {
                        "title": title,
                        "author": data.get("author_name", data.get("author", "")),
                        "provider": provider["name"]
                    }
            except Exception as e:
                logger.error(f"OEmbed fetch failed for {provider['name']}: {e}")
    
    return {"title": "Unknown URL", "author": "Unknown", "provider": "Web Link", "description": url}

async def generate_suno_prompt(
    text: str,
    youtube_url: str = "",
    image_path: Optional[str] = None,
    mode: str = "auto",
    options: Dict[str, Any] = None,
    theme: str = ""
) -> Dict[str, Any]:
    ensure_gemini_configured()
    if options is None:
        options = {"searchEngine": "none", "modelName": "gemini-2.5-flash", "lyricsLanguage": "Japanese"}
    
    model_name = normalize_model_name(options.get("modelName"))

    prompt_parts = []
    video = None
    watched = ""        # what the model sees besides the text: "image", "video" or ""

    if image_path and os.path.exists(image_path):
        if Path(image_path).suffix.lower() in VIDEO_SUFFIXES:
            video = await asyncio.to_thread(_upload_video, image_path)
            prompt_parts.append(video)
            watched = "video"
        else:
            import PIL.Image
            prompt_parts.append(PIL.Image.open(image_path))
            watched = "image"

    youtube_id = YOUTUBE_ID.search(youtube_url or "")
    if options.get("enableVideoAnalysis") and youtube_id and not video:
        prompt_parts.append(genai.protos.Part(file_data=genai.protos.FileData(
            file_uri=f"https://www.youtube.com/watch?v={youtube_id.group(1)}")))
        watched = "video"

    meta_prompt = f"Current Generation Mode: {mode}. \n"
    url_metadata = await asyncio.to_thread(fetch_url_metadata, youtube_url) if youtube_url else None

    if url_metadata:
        meta_prompt += f"=== MEDIA INFO ===\nTitle: {url_metadata['title']}\nArtist: {url_metadata['author']}\nSource: {url_metadata['provider']}\n"
        if url_metadata.get("description"):
            meta_prompt += f"Context: {url_metadata['description']}\n"
        meta_prompt += "\nINSTRUCTION: Analyze this media information to determine the musical style, genre, and lyrical themes. \n"

    if options.get("searchEngine", "none") != "none":
        subject = "\n".join(filter(None, [
            youtube_url, url_metadata and f"{url_metadata['title']} / {url_metadata['author']}", theme, text]))
        found = await _research(model_name, subject) if subject else ""
        if found:
            meta_prompt += f"\n=== GOOGLE SEARCH RESULT ===\n{found}\n"

    if watched == "image":
        meta_prompt += "\nINSTRUCTION: Analyze the uploaded image. Focus on the **visual mood, atmosphere, and lighting** to determine the musical style.\n"
    elif watched == "video":
        meta_prompt += ("\nINSTRUCTION: Watch and listen to the video. Base the genre, tempo, instruments, voice and mood on what is "
                        "**actually heard and seen in it**. Do not transcribe or quote its lyrics.\n")

    if theme:
        meta_prompt += f"\nUser Provided Theme/Concept: \"{theme}\"\nIMPORTANT: Incorporate this theme into the lyrics and style analysis.\n"

    if text:
        meta_prompt += f"\nCurrent Prompt Context: {text}\n"

    if options.get("lyricsLanguage") == "English":
        meta_prompt += "\n[言語指定] 歌詞はすべて「英語（English）」で記述してください。日本語は使用しないでください。\n"
    else:
        meta_prompt += "\n[言語指定] 歌詞のベースは「日本語」としてください。\n"
    meta_prompt += mode_instruction(mode)

    prompt_parts.append(meta_prompt)

    generation_config = {
        "temperature": 0.4,
        "response_mime_type": "application/json"
    }

    try:
        max_retries = 3
        for attempt in range(max_retries):
            try:
                response = await generate_content_with_fallback(
                    model_name=model_name,
                    prompt_parts=prompt_parts,
                    generation_config=generation_config,
                    system_instruction=SYSTEM_INSTRUCTION
                )
                parsed = parse_gemini_json_text(response.text)
                return normalize_suno_response(parsed)
            except (json.JSONDecodeError, ValueError) as e:
                logger.warning(f"JSON parse/normalization error on attempt {attempt + 1}: {e}. Retrying...")
                if attempt == max_retries - 1:
                    logger.error(f"Failed to parse Gemini response after {max_retries} attempts")
                    return {"error": f"Failed to parse AI response: {str(e)}", "raw": response.text if 'response' in locals() else ""}
                await asyncio.sleep(1)
            except Exception as e:
                logger.error(f"Gemini API error on attempt {attempt + 1}: {e}")
                if attempt == max_retries - 1:
                    error_msg = str(e)
                    if "429" in error_msg or "quota" in error_msg.lower():
                        return {"error": "Gemini API の無料利用枠に達しました。しばらく待ってから再試行するか、Gemini 2.5 Flash に切り替えてください。"}
                    return {"error": f"Gemini API error: {error_msg}"}
                await asyncio.sleep(2)
    finally:
        if video is not None:
            try:
                await asyncio.to_thread(video.delete)
            except Exception as e:
                logger.warning(f"Could not delete the uploaded video: {e}")

    return {"error": "Failed after max retries"}

async def structure_lyrics(
    raw_lyrics: str,
    language: str = "ja",
    model_name: str = "gemini-2.5-flash"
) -> str:
    ensure_gemini_configured()
    model_name = normalize_model_name(model_name)
    instruction = """You are a lyrics formatter specialized for Suno AI.
Your task is to structure raw lyrics into a format optimized for music generation.
Output ONLY the tagged lyrics. No explanations.
"""
    prompt = f"{instruction}\n\nLyrics to format:\n{raw_lyrics}"
    response = await generate_content_with_fallback(model_name, prompt)
    return response.text.strip()

async def generate_from_selected_title(
    selected_title: str,
    original_analysis: str,
    style_candidates: List[str],
    options: Dict[str, Any] = None,
    mode: str = "auto"
) -> Dict[str, Any]:
    ensure_gemini_configured()
    if options is None:
        options = {"modelName": "gemini-2.5-flash", "lyricsLanguage": "Japanese"}
    
    model_name = normalize_model_name(options.get("modelName"))

    style_candidates_text = "\n".join(style_candidates)

    prompt = f"""
## タスク
以下の分析結果と選択されたタイトルに基づいて、Suno v4.5用の楽曲プロンプトを2パターン生成してください。

## 分析結果
{original_analysis}

## 選択されたタイトル
{selected_title}

## スタイル候補（参考）
{style_candidates_text}

## 出力ルール
- bestSelection: 選択されたタイトルに最も適したスタイルと歌詞を生成
- alternativeSelection: 同じタイトルで異なるアプローチ（変化球）を提案
- commentは必ず日本語で記述すること
"""
    if options.get("lyricsLanguage") == "English":
        prompt += "\n[言語指定] 歌詞はすべて「英語（English）」で記述してください。日本語は使用しないでください。\n"
    else:
        prompt += "\n[言語指定] 歌詞のベースは「日本語」としてください。\n"
    prompt += mode_instruction(mode)

    generation_config = {
        "temperature": 0.4,
        "response_mime_type": "application/json"
    }

    max_retries = 3
    for attempt in range(max_retries):
        try:
            response = await generate_content_with_fallback(
                model_name=model_name,
                prompt_parts=prompt,
                generation_config=generation_config,
                system_instruction=SYSTEM_INSTRUCTION
            )
            parsed = parse_gemini_json_text(response.text)
            normalized = normalize_suno_response(parsed)
            normalized["bestSelection"]["title"] = selected_title
            normalized["alternativeSelection"]["title"] = selected_title
            return normalized
        except (json.JSONDecodeError, ValueError) as e:
            logger.warning(f"Phase 2 JSON parse error on attempt {attempt + 1}: {e}. Retrying...")
            if attempt == max_retries - 1:
                logger.error(f"Failed to parse Phase 2 response after {max_retries} attempts")
                return {"error": "Failed to parse AI response", "raw": response.text if 'response' in locals() else ""}
            await asyncio.sleep(1)
        except Exception as e:
            logger.error(f"Phase 2 API error on attempt {attempt + 1}: {e}")
            if attempt == max_retries - 1:
                error_msg = str(e)
                if "429" in error_msg or "quota" in error_msg.lower():
                    return {"error": "Gemini API の無料利用枠に達しました。しばらく待ってから再試行するか、Gemini 2.5 Flash に切り替えてください。"}
                return {"error": f"Gemini API error: {error_msg}"}
            await asyncio.sleep(2)
            
    return {"error": "Failed after max retries"}

async def generate_title(
    lyrics: str,
    theme: str,
    prompt: str,
    model_name: str = "gemini-2.5-flash"
) -> str:
    ensure_gemini_configured()
    model_name = normalize_model_name(model_name)
    instruction = """
        You are a visionary music producer and poet.
        Your task is to create a compelling, bilingual title for a song based on its lyrics, theme, and musical style.
        Return ONLY the title in "Japanese Title / English Title" format.
    """
    user_content = f"Theme: {theme}\nStyle/Prompt: {prompt}\nLyrics: {lyrics[:1000]}"
    
    response = await generate_content_with_fallback(model_name, f"{instruction}\n\n{user_content}")
    return response.text.strip()

async def generate_style_from_lyrics(
    lyrics: str,
    url: str = "",
    theme: str = "",
    language: str = "ja",
    model_name: str = "gemini-2.5-flash"
) -> str:
    ensure_gemini_configured()
    model_name = normalize_model_name(model_name)
    prompt = f"Generate a Suno style prompt (comma-separated tags) for these lyrics:\n{lyrics[:1000]}\nTheme: {theme}\nURL Info: {url}"
    response = await generate_content_with_fallback(model_name, prompt)
    return response.text.strip()

async def llm_proxy(body: Dict[str, Any]) -> Dict[str, Any]:
    """
    Proxies LLM requests to Gemini.
    """
    ensure_gemini_configured()
    model_name = normalize_model_name(body.get("model"))
    messages = body.get("messages", [])
    system_instruction = body.get("system_instruction", SYSTEM_INSTRUCTION)
    
    # Convert message format
    history = []
    current_message = ""
    for msg in messages:
        if msg["role"] == "user":
            current_message = msg["content"]
        elif msg["role"] == "assistant":
            history.append({"role": "user", "parts": [current_message]})
            history.append({"role": "model", "parts": [msg["content"]]})
            current_message = ""
            
    # Proxy implementation using fallback logic
    if current_message:
        # Convert history for chat
        prompt_parts = []
        for h in history:
            prompt_parts.extend(h["parts"])
        prompt_parts.append(current_message)
        
        response = await generate_content_with_fallback(
            model_name=model_name,
            prompt_parts=prompt_parts,
            system_instruction=system_instruction
        )
        return {"content": response.text}
    
    return {"error": "No user message found"}
