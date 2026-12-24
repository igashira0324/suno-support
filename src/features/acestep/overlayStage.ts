/** 歌付与の処理段階。サーバーは英語で返すので、画面に出す日本語にする。 */
const EXACT: Record<string, string> = {
    'Analyzing instrumental (BPM/key)': 'インストを解析中 (BPM/キー)',
    'Generating vocals with ACE-Step': 'AI が歌声を生成中',
    'Separating vocal stem': '歌声を分離中',
    'Assembling the sections': '区間をつないでいます',
    'Converting vocal to reference voice': '参照声に声質変換中',
    'Mixing onto original instrumental': '元インストにミックス中',
    Finalizing: '仕上げ中',
};

const verb = (stage: string) => (stage.startsWith('Generating') ? 'AI が歌声を生成中' : '歌声を分離・採点中');

const PATTERNS: [RegExp, (m: RegExpMatchArray) => string][] = [
    // 区間ごとに作るとき:「… (round 2, section 3/6 [Chorus], take 5/12)」
    [/^(Generating vocals with ACE-Step|Separating and scoring the vocal) \(round (\d+), section (\d+)\/(\d+)/,
        m => `${verb(m[1])} (${m[2]} 巡目・区間 ${m[3]}/${m[4]})`],
    // 曲全体を一度に作るとき:「… (take 2/4)」
    [/^(Generating vocals with ACE-Step|Separating and scoring the vocal) \(take (\d+)\/(\d+)\)/,
        m => `${verb(m[1])} (テイク ${m[2]}/${m[3]})`],
    [/^Generating a guide take[^(]*\((\d+)\/(\d+)\)/, m => `下歌（区間の位置決め用）を生成中 (${m[1]}/${m[2]})`],
    [/^Generating a guide take/, () => '下歌（区間の位置決め用）を生成中'],
    [/^Separating and scoring the guide take/, () => '下歌を分離・採点中'],
];

/** 知らない文字列はそのまま返す (サーバーが日本語で送ってくるものもある)。 */
export function overlayStage(stage?: string | null, fallback = '処理中'): string {
    if (!stage) return fallback;
    for (const [pattern, text] of PATTERNS) {
        const found = stage.match(pattern);
        if (found) return text(found);
    }
    return EXACT[stage] ?? stage;
}
