/**
 * Suno Architect API Client
 * Centralized API client for all backend communication.
 * Handles base URL configuration and provides common request patterns.
 */

export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8100';

export class ApiError extends Error {
  status: number;
  detail?: any;

  constructor(message: string, status: number, detail?: any) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

/** サーバーのエラー本文から、画面に出せる文を取り出す。入力の検証エラー (422) は detail が配列で来る。 */
export function errorText(body: any, fallback: string): string {
  const detail = body?.detail ?? body?.error ?? body?.message;
  if (typeof detail === 'string' && detail.trim()) return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    return detail
      .map((d) => {
        const where = Array.isArray(d?.loc) ? d.loc.filter((part: unknown) => part !== 'body').join('.') : '';
        return `${where ? `${where}: ` : ''}${d?.msg ?? JSON.stringify(d)}`;
      })
      .join(' / ');
  }
  if (detail && typeof detail === 'object') return detail.message ?? JSON.stringify(detail);
  return fallback;
}

/** 起動ファイルはバックエンドと画面を同時に始める。ページを開いてからこの時間までは、バックエンドの準備を待つ。 */
const STARTUP_MS = 180_000;

class ApiClient {
  private baseUrl: string;
  /** バックエンドから一度でも応答があったか */
  private reached = false;

  constructor(baseUrl: string) {
    this.baseUrl = baseUrl;
  }

  /** 起動を待つ間につながらなかったら、少し待ってやり直す (wait のとき)。待たないと、開いたときの読み込みが失敗したままになる。 */
  private async send(url: string, options: RequestInit, wait: boolean): Promise<Response> {
    for (;;) {
      try {
        const response = await fetch(url, options);
        this.reached = true;
        return response;
      } catch (error) {
        if (!wait || this.reached || performance.now() > STARTUP_MS) throw error;
        await new Promise((resume) => window.setTimeout(resume, 1500));
      }
    }
  }

  private async request<T>(endpoint: string, options: RequestInit = {}, wait = false): Promise<T> {
    const url = `${this.baseUrl}${endpoint.startsWith('/') ? endpoint : `/${endpoint}`}`;
    
    const headers = {
      'Content-Type': 'application/json',
      ...options.headers,
    };

    const response = await this.send(url, { ...options, headers }, wait);

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}));
      throw new ApiError(
        errorText(errorData, `API request failed with status ${response.status}`),
        response.status,
        errorData
      );
    }

    return response.json();
  }

  // GET requests. wait: バックエンドの起動中なら、つながるまで待つ
  async get<T>(endpoint: string, { wait = true } = {}): Promise<T> {
    return this.request<T>(endpoint, { method: 'GET' }, wait);
  }

  // POST requests
  async post<T>(endpoint: string, body: any): Promise<T> {
    return this.request<T>(endpoint, {
      method: 'POST',
      body: JSON.stringify(body),
    });
  }

  // Multipart/Form-data (File uploads)
  async upload<T>(endpoint: string, formData: FormData): Promise<T> {
    const url = `${this.baseUrl}${endpoint.startsWith('/') ? endpoint : `/${endpoint}`}`;
    
    const response = await fetch(url, {
      method: 'POST',
      body: formData,
      // Note: We don't set Content-Type header here, let the browser set it with the boundary
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}));
      throw new ApiError(
        errorText(errorData, `Upload failed with status ${response.status}`),
        response.status,
        errorData
      );
    }

    return response.json();
  }
}

export const toApiUrl = (url?: string | null) => {
  if (!url) return '';
  if (/^(https?|blob|data):/.test(url)) return url;
  return `${API_BASE_URL}${url.startsWith('/') ? url : `/${url}`}`;
};

export const apiClient = new ApiClient(API_BASE_URL);

/** 裏で走る処理の状態。サーバーの /task/{id} や各機能の status が返す形。 */
export interface TaskSnapshot {
  status: string;
  progress?: number;
  stage?: string;
  error?: string | null;
  result?: any;
  [key: string]: any;
}

/** もう変わらない状態か (完了・失敗・中止)。 */
export const isFinal = (status?: string) =>
  status === 'completed' || status === 'failed' || status === 'error' || status === 'cancelled';

/**
 * 処理の状態を、終わるまで繰り返し取りに行く。返り値を呼ぶと止まる。
 * 通信が一時的に切れても諦めない (サーバーの再起動中や、GPU の処理で応答が遅いときに結果を取り落とさないため)。
 */
export function watchTask<T extends TaskSnapshot = TaskSnapshot>(
  path: string,
  onUpdate: (task: T) => void,
  { interval = 2000 }: { interval?: number } = {},
): () => void {
  let timer: number | undefined;
  let stopped = false;
  let misses = 0;
  let last: T | null = null;

  const poll = async () => {
    try {
      const task = await apiClient.get<T>(path, { wait: false });
      if (stopped) return;
      misses = 0;
      last = task;
      stopped = isFinal(task.status);
      onUpdate(task);
    } catch (error) {
      if (stopped) return;
      if (error instanceof ApiError && error.status === 404) {
        stopped = true;
        onUpdate({ ...last, status: 'failed', error: 'この処理の記録がサーバーに残っていません。もう一度実行してください。' } as T);
        return;
      }
      misses += 1;
      if (misses === 3) {
        onUpdate({ status: 'processing', ...last, stage: 'サーバーに接続できません。再接続を待っています…' } as T);
      }
    }
    if (!stopped) timer = window.setTimeout(poll, interval);
  };

  void poll();
  return () => {
    stopped = true;
    window.clearTimeout(timer);
  };
}

/** 取得済みのデータをファイルとして保存する。 */
export function saveBlob(blob: Blob, filename: string): void {
  const blobUrl = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = blobUrl;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(blobUrl), 60_000);
}

/**
 * ファイルとして保存する。API は別のポートなので <a download> だけでは保存にならず、画面がその音源に置き換わって
 * 入力や結果がすべて消える。いったん取得してから保存する。
 */
export async function downloadFile(url: string, filename: string): Promise<void> {
  const response = await fetch(toApiUrl(url));
  if (!response.ok) throw new ApiError(`ダウンロードできませんでした (${response.status})`, response.status);
  saveBlob(await response.blob(), filename);
}

/** 走らせている処理の番号を覚えておき、ページを開き直しても続きを追えるようにする。 */
export const runningTask = {
  load<T>(key: string): T | null {
    try {
      return JSON.parse(window.localStorage.getItem(`suno.running.${key}`) ?? 'null') as T | null;
    } catch {
      return null;
    }
  },
  save(key: string, value: unknown) {
    try {
      window.localStorage.setItem(`suno.running.${key}`, JSON.stringify(value));
    } catch {
      /* 保存できなくても、開き直したときに追えないだけ */
    }
  },
  clear(key: string) {
    try {
      window.localStorage.removeItem(`suno.running.${key}`);
    } catch {
      /* 同上 */
    }
  },
};
export default apiClient;
