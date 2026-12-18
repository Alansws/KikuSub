import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, '..');

function read(rel) {
  return fs.readFileSync(path.join(root, rel), 'utf8');
}

function snippetRange(src, startTag, endTags) {
  const start = src.indexOf(startTag);
  assert.ok(start !== -1, `缺少 ${startTag}`);
  let end = -1;
  for (const tag of endTags) {
    const idx = src.indexOf(tag, start + startTag.length);
    if (idx !== -1 && (end === -1 || idx < end)) end = idx;
  }
  assert.ok(end !== -1, `缺少 ${startTag} 的结束边界`);
  return src.slice(start, end);
}

describe('工作台顶栏溢出菜单清理与 InfoTooltip 重构守卫', () => {
  it('ProposalMenu.svelte 已彻底删除', () => {
    const p = path.join(root, 'renderer/src/components/ai/ProposalMenu.svelte');
    assert.equal(fs.existsSync(p), false);
  });

  it('InfoTooltip.svelte 支持 pre-line 多行且按钮热区为 22×22', () => {
    const src = read('renderer/src/components/ui/InfoTooltip.svelte');
    assert.match(src, /white-space:\s*pre-line;/);
    const btnBlock = snippetRange(src, '.ui-tip-btn {', ['}']);
    assert.match(btnBlock, /width:\s*22px;/);
    assert.match(btnBlock, /height:\s*22px;/);
  });

  it('DualView.svelte 移除裸 more 与刷新对照，改为 [B 版 ⌄] 并将 InfoTooltip 移到 right 最右侧', () => {
    const src = read('renderer/src/views/DualView.svelte');
    assert.doesNotMatch(src, /name="more"/);
    assert.doesNotMatch(src, /刷新对照/);
    assert.match(src, /dual-b-trigger/);
    assert.match(src, /<span>B 版<\/span>/);

    const left = snippetRange(src, '{#snippet left()}', ['{#snippet center()}']);
    const right = snippetRange(src, '{#snippet right()}', ['{#snippet banners()}']);
    assert.doesNotMatch(left, /InfoTooltip/);
    assert.match(right, /InfoTooltip/);
  });

  it('PolishView.svelte 移除 ProposalMenu 与旧菜单文案，暴露显示理由与丢弃建议，并将 InfoTooltip 移到 right 最右侧', () => {
    const src = read('renderer/src/views/PolishView.svelte');
    assert.doesNotMatch(src, /ProposalMenu/);
    assert.doesNotMatch(src, /另存建议/);
    assert.doesNotMatch(src, /重新加载建议/);
    assert.doesNotMatch(src, /在右上角 ⋯ 菜单里/);
    assert.match(src, /data-discard-proposal/);
    assert.match(src, /显示理由/);

    const left = snippetRange(src, '{#snippet left()}', ['{#snippet center()}']);
    const right = snippetRange(src, '{#snippet right()}', ['{#snippet rail()}']);
    assert.doesNotMatch(left, /InfoTooltip/);
    assert.match(right, /InfoTooltip/);
  });

  it('ReshapeView.svelte 移除 ProposalMenu 与 ops 模式，并将顶栏 InfoTooltip 移到 right 最右侧', () => {
    const src = read('renderer/src/views/ReshapeView.svelte');
    assert.doesNotMatch(src, /ProposalMenu/);
    assert.doesNotMatch(src, /structure\.svelte/);
    assert.doesNotMatch(src, /局部结构修补/);
    assert.doesNotMatch(src, /在右上角 ⋯ 菜单里/);

    const left = snippetRange(src, '{#snippet left()}', ['{#snippet center()}']);
    const right = snippetRange(src, '{#snippet right()}', ['{#snippet rail()}']);
    assert.doesNotMatch(left, /InfoTooltip/);
    assert.match(right, /InfoTooltip/);
  });

  it('TranslateView.svelte 移除 ProposalMenu，保留 data-style-preview 与 data-discard-proposal，并将 InfoTooltip 移到 right 最右侧', () => {
    const src = read('renderer/src/views/TranslateView.svelte');
    assert.doesNotMatch(src, /ProposalMenu/);
    assert.doesNotMatch(src, /另存建议/);
    assert.doesNotMatch(src, /重新加载建议/);
    assert.doesNotMatch(src, /在右上角 ⋯ 菜单里/);
    assert.doesNotMatch(src, /更多操作/);
    assert.match(src, /data-style-preview/);
    assert.match(src, /data-discard-proposal/);

    const left = snippetRange(src, '{#snippet left()}', ['{#snippet center()}']);
    const right = snippetRange(src, '{#snippet right()}', ['{#snippet rail()}']);
    assert.doesNotMatch(left, /InfoTooltip/);
    assert.match(right, /InfoTooltip/);
  });
});
