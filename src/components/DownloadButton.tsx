import React, { useState } from 'react';
import { downloadFile } from '../api/client';

interface DownloadButtonProps {
  url: string;
  filename: string;
  className?: string;
  title?: string;
  children: React.ReactNode;
}

/** 音源などを保存するボタン。取得中は押せなくし、失敗したら理由を出す。 */
const DownloadButton: React.FC<DownloadButtonProps> = ({ url, filename, className, title, children }) => {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      await downloadFile(url, filename);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'ダウンロードできませんでした');
    } finally {
      setBusy(false);
    }
  };

  return (
    <button
      type="button"
      onClick={save}
      disabled={busy}
      title={error ?? title}
      className={`${className ?? ''} ${busy ? 'opacity-60 cursor-wait' : ''}`}
    >
      {children}
      {error && <span className="ml-2 text-xs text-rose-400">{error}</span>}
    </button>
  );
};

export default DownloadButton;
