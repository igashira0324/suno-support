/** 歌詞のタグに書く、歌い出しの時刻 ([Verse 1 @0:15.4])。読む側は server/overlay_sections.py。 */
const TIME_IN_TAG = /\s*@?\s*\d{1,2}:\d{2}(?:\.\d+)?\s*(?=[\]］)）】])/;

/** 秒 → 「1:02.5」。 */
export const tagTime = (seconds: number): string => {
    const tenths = Math.max(0, Math.round(seconds * 10));
    return `${Math.floor(tenths / 600)}:${String(Math.floor((tenths % 600) / 10)).padStart(2, '0')}${tenths % 10 ? `.${tenths % 10}` : ''}`;
};

/** 歌詞の row 行目 (0 始まり) のタグに、歌い出しの時刻を書く。もう書いてあれば書き換え、seconds が null なら消す。 */
export const withStart = (lyrics: string, row: number, seconds: number | null): string =>
    lyrics.split('\n').map((line, i) => {
        if (i !== row) return line;
        const plain = line.replace(TIME_IN_TAG, '');
        const closing = /^\s*[[［【]/.test(line) ? /\s*(?=[\]］】])/ : /\s*(?=[)）])/;
        return seconds === null ? plain : plain.replace(closing, ` @${tagTime(seconds)}`);
    }).join('\n');
