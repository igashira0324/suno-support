const AUDIO_EXTENSION = /\.(mp3|wav|flac|m4a|aac|ogg|oga|opus|webm|wma|aiff?)$/i;

/**
 * 音源として受け取れるファイルか。Windows では FLAC や M4A の種類 (MIME) が空になることがあり、
 * 種類だけで見ると正しい音源まで断ってしまうので、拡張子でも見る。
 */
export const isAudioFile = (file: File): boolean =>
    file.type.startsWith('audio/') || AUDIO_EXTENSION.test(file.name);

/** そのまま再生できる音声ファイルの URL か (YouTube などのページの URL は再生できない)。 */
export const isAudioUrl = (url: string): boolean => {
    try {
        return AUDIO_EXTENSION.test(new URL(url).pathname);
    } catch {
        return false;
    }
};
