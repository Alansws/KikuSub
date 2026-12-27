/**
 * 「从 A 卡自由引申出 B 卡」的轻量共享状态（零运行时 import，确保渲染层无环）。
 */

export const deriveLink = $state<{ sourceCardId: string; relationNote: string }>({
  sourceCardId: '',
  relationNote: '',
});

export function setDeriveLink(sourceCardId: string, relationNote = ''): void {
  deriveLink.sourceCardId = String(sourceCardId || '');
  deriveLink.relationNote = String(relationNote || '').slice(0, 80);
}

export function clearDeriveLink(): void {
  deriveLink.sourceCardId = '';
  deriveLink.relationNote = '';
}
