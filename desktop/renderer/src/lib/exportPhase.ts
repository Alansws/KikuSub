/**
 * 导出面板的显式有限状态机（`ExportPhase`，纯函数、零 runes）。
 *
 * 将原来分散在 `exporter` 上的多个独立布尔值（`running` / `planLoading` /
 * `stylesLoaded` / `optionsLoaded`）收敛为单一确定性状态迁移，杜绝非法组合态，
 * 同时通过派生读口与既有布尔字段保持 100% 兼容。
 */

export type ExportPhase =
  | 'idle'
  | 'loading_meta'
  | 'planning'
  | 'ready'
  | 'running'
  | 'completed'
  | 'error';

export interface ExportPhaseState {
  phase: ExportPhase;
  optionsLoaded: boolean;
  stylesLoaded: boolean;
  hasPlan: boolean;
  error: string;
}

export type ExportPhaseEvent =
  | { type: 'LOAD_META_START' }
  | { type: 'OPTIONS_LOADED' }
  | { type: 'STYLES_LOADED' }
  | { type: 'META_ERROR'; error: string }
  | { type: 'PLAN_START' }
  | { type: 'PLAN_OK' }
  | { type: 'PLAN_ERROR'; error: string }
  | { type: 'EXPORT_START' }
  | { type: 'EXPORT_DONE' }
  | { type: 'EXPORT_ERROR'; error: string }
  | { type: 'EXPORT_CANCELLED' }
  | { type: 'RESET' };

export const INITIAL_EXPORT_PHASE_STATE: ExportPhaseState = {
  phase: 'idle',
  optionsLoaded: false,
  stylesLoaded: false,
  hasPlan: false,
  error: '',
};

export function transitionExportPhase(
  state: ExportPhaseState,
  event: ExportPhaseEvent,
): ExportPhaseState {
  switch (event.type) {
    case 'RESET':
      return {
        phase: 'idle',
        optionsLoaded: state.optionsLoaded,
        stylesLoaded: state.stylesLoaded,
        hasPlan: false,
        error: '',
      };

    case 'LOAD_META_START':
      if (state.phase === 'running') return state;
      return { ...state, phase: 'loading_meta', error: '' };

    case 'OPTIONS_LOADED': {
      const next: ExportPhaseState = { ...state, optionsLoaded: true };
      if (state.phase === 'loading_meta' && state.stylesLoaded) {
        next.phase = state.hasPlan ? 'ready' : 'idle';
      }
      return next;
    }

    case 'STYLES_LOADED': {
      const next: ExportPhaseState = { ...state, stylesLoaded: true };
      if (state.phase === 'loading_meta' && state.optionsLoaded) {
        next.phase = state.hasPlan ? 'ready' : 'idle';
      }
      return next;
    }

    case 'META_ERROR':
      if (state.phase === 'running') return state;
      return { ...state, phase: 'error', error: event.error };

    case 'PLAN_START':
      if (state.phase === 'running') return state;
      return { ...state, phase: 'planning', error: '' };

    case 'PLAN_OK':
      return {
        ...state,
        hasPlan: true,
        phase: state.phase === 'running' ? 'running' : 'ready',
        error: '',
      };

    case 'PLAN_ERROR':
      return {
        ...state,
        hasPlan: false,
        phase: state.phase === 'running' ? 'running' : 'error',
        error: event.error,
      };

    case 'EXPORT_START':
      if (state.phase === 'running') return state;
      return { ...state, phase: 'running', error: '' };

    case 'EXPORT_DONE':
      if (state.phase !== 'running') return state;
      return { ...state, phase: 'completed', error: '' };

    case 'EXPORT_ERROR':
      return { ...state, phase: 'error', error: event.error };

    case 'EXPORT_CANCELLED':
      return {
        ...state,
        phase: state.hasPlan ? 'ready' : 'idle',
        error: '',
      };
  }
}

export function deriveExportFlags(state: ExportPhaseState) {
  return {
    phase: state.phase,
    running: state.phase === 'running',
    planLoading: state.phase === 'planning',
    optionsLoaded: state.optionsLoaded,
    stylesLoaded: state.stylesLoaded,
  };
}
