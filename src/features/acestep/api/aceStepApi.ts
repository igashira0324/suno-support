import { apiClient } from '../../../api/client';
import { AceStepState, OverlayPlan, PastRun } from '../types';
import { clock } from '../../../clock';
import { modeName } from '../models';

export const aceStepApi = {
  /**
   * Start ACE-Step generation task
   */
  generate: async (state: Partial<AceStepState> & { src_audio_path?: string | null, reference_audio_path?: string | null }) => {
    // ほかのモードで触った設定は送らない (画面に出ていない値が効いてしまうため)
    const hasSource = ['cover', 'repaint', 'lego', 'complete'].includes(state.task_type ?? '');
    const isRepaint = state.task_type === 'repaint';
    const params = {
      prompt: state.prompt,
      lyrics: state.lyrics,
      thinking: state.thinking,
      inference_steps: state.inference_steps,
      guidance_scale: state.guidance_scale,
      use_random_seed: state.useRandomSeed,
      seed: state.useRandomSeed ? -1 : state.seed,
      batch_size: state.batch_size,
      duration: hasSource ? -1 : state.duration,
      language: state.language,
      model: state.model,
      sample_mode: state.sample_mode,
      sample_query: state.sample_query,
      task_type: state.task_type,
      ...(state.task_type === 'cover' ? { audio_cover_strength: state.audio_cover_strength } : {}),
      ...(isRepaint ? { repainting_start: state.repainting_start, repainting_end: state.repainting_end } : {}),
      src_audio_path: state.src_audio_path,
      use_adg: state.useAdg,
      reference_audio_path: state.reference_audio_path,
      track_name: state.legoTrackName,
      shift: state.shift,
      infer_method: state.infer_method,
      bpm: state.bpm ?? null,
      key_scale: state.keyScale || null,
      time_signature: state.timeSignature || null,
    };

    return apiClient.post<{ task_id: string }>('/acestep/generate', params);
  },

  /**
   * Analyze an audio source's BPM / key / duration (for metadata locking)
   */
  analyzeProfile: async (params: { audio_path?: string; url?: string }) => {
    return apiClient.post<{ bpm: number | null; key_scale: string | null; duration: number | null }>(
      '/acestep/analyze-profile', params
    );
  },

  /**
   * Upload source audio for ACE-Step
   */
  uploadSource: async (file: File) => {
    const formData = new FormData();
    formData.append('file', file);
    return apiClient.upload<{ path: string }>('/acestep/upload-source', formData);
  },

  /**
   * Download audio from URL
   */
  downloadUrl: async (url: string) => {
    return apiClient.post<{ path: string }>('/acestep/download-url', { url });
  },

  /**
   * Extract lyrics from URL or audio path
   */
  extractLyrics: async (params: { url?: string; audio_path?: string; language?: string }) => {
    return apiClient.post<{ lyrics: string }>('/acestep/extract-lyrics', params);
  },

  /**
   * Proxy LLM request
   */
  llmProxy: async (body: any) => {
    return apiClient.post<any>('/acestep/llm-proxy', body);
  },

  /**
   * Generate music with MiniMax (Secondary)
   */
  generateMinimax: async (lyrics: string, prompt: string) => {
    return apiClient.post<any>('/acestep/minimax/generate', { lyrics, prompt });
  },

  /**
   * Post-process (Fade/Trim) audio
   */
  postProcess: async (params: { file_url: string; fade_duration: number; auto_trim: boolean }) => {
    return apiClient.post<any>('/acestep/post-process', params);
  },

  /**
   * 伴奏付与: できた伴奏に、元のトラックを重ねた版を作る。返る番号は /task/{id} で追う
   */
  withSource: async (taskId: string) => {
    return apiClient.post<{ task_id: string }>(`/acestep/generated/${taskId}/with-source`, {});
  },

  /**
   * Start separation (for Voice Change)
   */
  separate: async (fileUrl: string) => {
    // P0-1: Use separate-url for JSON payload compatibility
    return apiClient.post<{ task_id: string }>('/acestep/separate-url', { file_url: fileUrl });
  },

  /**
   * Start voice conversion task
   */
  voiceConvert: async (formData: FormData) => {
    return apiClient.upload<{ task_id: string }>('/acestep/voice-convert', formData);
  },

  /**
   * Add AI vocals to an instrumental while preserving the original instrumental exactly.
   * Returns a task_id polled via getTaskStatus (/task/{id}).
   */
  generateVocalsOverlay: async (params: {
    instrumental_url: string;
    source_name?: string;
    prompt: string;
    lyrics: string;
    language: string;
    takes: number;
    mode?: 'sections' | 'whole';
    max_takes?: number;
    guide_takes?: number;
    vocal_level_db: number;
    master: boolean;
    inference_steps: number;
    guidance_scale: number;
    shift: number;
    infer_method: string;
    seed: number;
    use_voice_conversion?: boolean;
    reference_audio_path?: string | null;
    vc_diffusion_steps?: number;
    vc_pitch_shift?: number;
    normalize_lyrics?: boolean;
    lyrics_script?: 'auto' | 'kana' | 'romaji';
    repeat_chorus?: boolean;
  }) => {
    return apiClient.post<{ task_id: string }>('/acestep/generate-vocals-overlay', params);
  },

  /**
   * Where a vocal overlay would sing each lyric section, before the long run (CPU only; about 15 s for a new song).
   */
  planOverlay: async (params: { instrumental_url: string; lyrics: string; repeat_chorus: boolean }) => {
    return apiClient.post<OverlayPlan>('/acestep/vocals-overlay/plan', params);
  },

  /**
   * Re-mix a finished vocal overlay with another of its takes. Returns the updated task result.
   */
  selectOverlayTake: async (taskId: string, take: number) => {
    return apiClient.post<any>(`/acestep/vocals-overlay/${taskId}/select-take`, { take });
  },

  /**
   * Re-sing a finished vocal overlay with the DiffSinger voice (melody and timing from the takes).
   * remix: only change how loud the voice is; takes seconds when the voice sung before can be used again.
   */
  startOverlayResing: async (taskId: string, vocalLevelDb: number, remix: boolean) => {
    return apiClient.post<any>(`/acestep/vocals-overlay/${taskId}/resing`, { vocal_level_db: vocalLevelDb, remix });
  },

  getOverlayResing: async (taskId: string) => {
    return apiClient.get<any>(`/acestep/vocals-overlay/${taskId}/resing`);
  },

  /**
   * Finished runs that are still on disk, newest first (歌付与 and the other modes).
   */
  pastRuns: async (): Promise<PastRun[]> => {
    const [overlays, others] = await Promise.all([
      apiClient.get<{ runs: any[] }>('/acestep/vocals-overlay'),
      apiClient.get<{ runs: any[] }>('/acestep/generated'),
    ]);
    return [
      ...overlays.runs.map((r): PastRun => ({
        kind: 'overlay',
        taskId: r.task_id,
        created: r.created,
        title: r.source_name || r.first_line || r.task_id,
        detail: [
          '歌付与', r.duration ? clock(r.duration) : '',
          r.total_lines ? `歌詞 ${r.total_lines} 行中 ${r.matched_lines ?? 0} 行を認識` : '',
          r.resung ? '歌い直しあり' : '',
          r.source_name ? r.first_line : '',
        ].filter(Boolean).join('・'),
        files: [],
      })),
      ...others.runs.map((r): PastRun => ({
        kind: 'engine',
        taskId: r.task_id,
        created: r.created,
        title: r.first_line || r.prompt || r.task_id,
        detail: [r.task_type ? modeName(r.task_type) : '', r.first_line ? r.prompt : ''].filter(Boolean).join('・'),
        files: r.files,
      })),
    ].sort((a, b) => b.created - a.created);
  },

  /**
   * The stored result of a finished 歌付与.
   */
  getOverlayRun: async (taskId: string) => {
    return apiClient.get<{ result: any; source_name?: string | null }>(`/acestep/vocals-overlay/${taskId}`);
  },

  /**
   * Ask the backend to stop one of its own tasks (歌付与, separation, voice conversion).
   */
  cancelTask: async (taskId: string) => {
    return apiClient.post<any>(`/task/${taskId}/cancel`, {});
  },

  /**
   * Check ACE-Step health/readiness
   */
  health: async () => {
    return apiClient.get<{ models?: string[] | null }>('/acestep/health');
  }
};

