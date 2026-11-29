/**
 * 行内原声试听的展示元数据：在不改动 `lib/audition.svelte.ts` 的前提下，
 * 让 `AuditionMiniBar` 能够显示当前试听条目的时间码与台本摘要。
 */
import { audition, auditionRange, stopAudition } from '../../lib/audition.svelte';

export const auditionMeta = $state({
  tc: '',
  label: '',
  text: '',
});

export function auditionCue(opts: {
  key: string;
  start: number;
  end: number;
  mediaSrc: string;
  unplayable?: boolean;
  tc: string;
  label?: string;
  text?: string;
}): void {
  auditionRange(opts.key, opts.start, opts.end, opts.mediaSrc, {
    unplayable: opts.unplayable,
  });
  if (audition.key === opts.key) {
    auditionMeta.tc = opts.tc;
    auditionMeta.label = opts.label ?? '';
    auditionMeta.text = opts.text ?? '';
  } else {
    auditionMeta.tc = '';
    auditionMeta.label = '';
    auditionMeta.text = '';
  }
}

export { audition, stopAudition };
