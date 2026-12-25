/**
 * 单源共享响应式词库 Trie Matcher。
 *
 * 带 `(id, term)` 轻量签名缓存：在个人词库页改释义、打标签或连续 SRS 评分时，
 * 后台 Keep-Alive 的核对台 0ms 零重建；`ReviewStage` 与 `ReviewTable` 共享同一份实例。
 */

import { captionPrefs } from './captionStyleState.svelte';
import { lexicon } from './lexicon.svelte';
import { modulePrefs } from './modulePrefs.svelte';
import { buildLexiconMatcher, type LexiconMatcher } from './lexiconMatch';

let cachedKey = '';
let cachedMatcher: LexiconMatcher | null = null;

const matcher = $derived.by<LexiconMatcher | null>(() => {
  if (!modulePrefs.lexiconEnabled || !captionPrefs.lexiconHighlight || lexicon.cards.length === 0) {
    return null;
  }
  const key = lexicon.cards.map((c) => `${c.id}\u0000${c.term}`).join('\n');
  if (key !== cachedKey) {
    cachedKey = key;
    cachedMatcher = buildLexiconMatcher(lexicon.cards);
  }
  return cachedMatcher;
});

export function getLexiconMatcher(): LexiconMatcher | null {
  return matcher;
}
