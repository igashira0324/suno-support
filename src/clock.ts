/** 秒 → 「3:05」。まだ分からない長さ (NaN など) は「0:00」。 */
export const clock = (seconds?: number | null): string => {
    const whole = Number.isFinite(seconds) ? Math.max(0, Math.floor(seconds as number)) : 0;
    return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`;
};

/** 秒 → 「3 分 5 秒」。 */
export const minutesAndSeconds = (seconds: number): string => {
    const whole = Math.round(seconds);
    return `${Math.floor(whole / 60)} 分 ${whole % 60} 秒`;
};
