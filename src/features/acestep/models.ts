import { AceStepState, AceStepTaskType } from './types';

export const TURBO = 'acestep-v15-turbo';
export const BASE = 'acestep-v15-base';

export const MODELS: { id: string; label: string }[] = [
    { id: TURBO, label: 'ACE-Step v1.5 Turbo（速い・8 step）' },
    { id: 'acestep-v15-sft', label: 'ACE-Step v1.5 SFT（音質重視・50 step・遅い）' },
    { id: BASE, label: 'ACE-Step v1.5 Base（全モード対応・32〜50 step）' },
];

const MODE_NAMES: Partial<Record<AceStepTaskType, string>> = {
    text2music: 'Text2Music', cover: 'Cover', repaint: 'Repaint', lego: 'Lego', vocal_overlay: '歌付与', complete: '伴奏付与',
};
/** モードの、画面での呼び名。 */
export const modeName = (mode: string): string => MODE_NAMES[mode as AceStepTaskType] ?? mode;

/** Base モデルでしか動かないモード。 */
export const BASE_ONLY: AceStepTaskType[] = ['lego', 'vocal_overlay', 'complete'];
/** 元になる音源が要るモード。 */
export const NEEDS_SOURCE: AceStepTaskType[] = ['cover', 'repaint', 'lego', 'vocal_overlay', 'complete'];

/** モデルを替え、ステップ数などもそのモデルに合う値へ直す (turbo は 8 step 用に蒸留されていて、base / sft は 32〜50 step 要る)。 */
export function withModel(state: AceStepState, model: string): AceStepState {
    if (model === TURBO) {
        return { ...state, model, inference_steps: Math.min(state.inference_steps, 8) };
    }
    const steps = model === BASE ? 32 : 50;
    return {
        ...state,
        model,
        inference_steps: state.inference_steps < 16 ? steps : state.inference_steps,
        shift: state.shift <= 1.0 ? 3.0 : state.shift,
    };
}
