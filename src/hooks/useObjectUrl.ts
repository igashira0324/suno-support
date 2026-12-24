import { useEffect, useState } from 'react';

/** ファイルを再生・表示するための一時 URL。ファイルが変わるか画面を離れると、前の URL を解放する。 */
export function useObjectUrl(file?: Blob | null): string {
  const [url, setUrl] = useState('');

  useEffect(() => {
    if (!file) {
      setUrl('');
      return;
    }
    const next = URL.createObjectURL(file);
    setUrl(next);
    return () => URL.revokeObjectURL(next);
  }, [file]);

  return url;
}
