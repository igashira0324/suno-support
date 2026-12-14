import { toApiUrl } from '../../api/client';
import { OverlayResult } from './types';

/** 歌付与タスクのサーバー側 result を、テイク一覧の表示用に直す。テイクが無ければ null。 */
export const overlayResultOf = (taskId: string, r: any): OverlayResult | null => {
    if (!Array.isArray(r?.takes) || r.takes.length === 0) return null;
    return {
        taskId,
        takes: r.takes.map((t: any) => ({ ...t, vocal_url: t.vocal_url ? toApiUrl(t.vocal_url) : null })),
        selectedTake: r.selected_take ?? null,
        mode: r.mode === 'sections' ? 'sections' : 'whole',
        sections: Array.isArray(r.sections) ? r.sections : null,
        sectionPlacement: r.section_placement ?? null,
        matchedLines: r.matched_lines ?? null,
        totalLines: r.total_lines ?? null,
    };
};
