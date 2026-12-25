import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { NAV_GROUPS, UTILITY_ITEMS, stageOf, viewLabel } from '../renderer/src/lib/viewMeta.ts';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const src = (rel) => fs.readFileSync(path.join(ROOT, 'renderer/src', rel), 'utf8');

test('AI 润色在侧栏只有一个入口，资源库收敛为个人词库与译制规范两项', () => {
  const views = NAV_GROUPS.flatMap((group) => group.items.map((item) => item.view));
  assert.equal(views.filter((view) => view === 'polish').length, 1);
  assert.equal(views.includes('reshape'), false);
  assert.equal(views.includes('prompts'), false);
  assert.equal(views.includes('glossary'), false);
  assert.equal(UTILITY_ITEMS.length, 2);
  assert.deepEqual(
    UTILITY_ITEMS.map((item) => item.view),
    ['lexicon', 'style'],
  );
  assert.equal(views.length + UTILITY_ITEMS.length, 9);
  assert.equal(UTILITY_ITEMS.some((item) => item.view === 'settings'), false);
});

test('兼容路由仍有名字：⌘5/⌘6 落到同一 AI 润色产品叙事', () => {
  // 2026-12-14 T5：两个子页签改名为「锁轴润色 / 重排润色」（旧称 只改文字 / 重排断句）。
  assert.equal(viewLabel('polish'), 'AI 润色 · 锁轴润色');
  assert.match(viewLabel('reshape'), /AI 润色/);
  assert.deepEqual(viewLabel('reshape'), 'AI 润色 · 重排润色');
  assert.equal(stageOf('reshape').stage, stageOf('polish').stage);
  const sidebar = src('components/Sidebar.svelte');
  // 侧栏那一个「AI 润色」入口要认得两个子页签（高亮），并且落回**上次停的那一页**
  // （一律 setView('polish') 会把在重排断句里改到一半的人扔回初始态）。
  assert.match(sidebar, /isAiView\(app\.view\)/);
  assert.match(sidebar, /view === 'polish'[\s\S]*openAiPolish\(\)/);
});

test('核心视图 Keep-Alive：不再用 key 销毁重建，隐藏只切 display', () => {
  const appSource = src('App.svelte');
  const app = appSource.split('</script>')[1];
  assert.doesNotMatch(app, /\{#key app\.view\}/);
  assert.match(app, /visitedViews/);
  assert.match(app, /class:view-hidden/);
  assert.match(app, /<AiPolishPage/);
  // 离开核对台必须**幂等地暂停**：用 toggle（api_play）当暂停会在
  // `play.playing` 说谎时把暂停的视频重新拉起来；用镜像做前置条件同理。
  assert.match(appSource, /view !== 'review'\) review\?\.api_pause\(\)/);
  assert.doesNotMatch(appSource, /view !== 'review' && play\.playing/);
  assert.match(app, /\.view-hidden\s*\{\s*display:\s*none/);
});

test('锁轴与重排同页双模式，两个子视图都保留挂载', () => {
  const page = src('views/AiPolishPage.svelte');
  assert.match(page, /<PolishView/);
  assert.match(page, /<ReshapeView/);
  assert.match(page, /锁轴润色/);
  assert.match(page, /重排润色/);
  assert.equal((page.match(/class:mode-hidden/g) || []).length, 2);
});

test('离线接力卡片接线到导入页，并调用 relinkOfflineSession', () => {
  const view = src('views/ImportView.svelte');
  assert.match(view, /<OfflineSessionCard/);
  assert.match(view, /relinkOfflineSession\(file\)/);
  const card = src('components/OfflineSessionCard.svelte');
  assert.match(card, /上次工程离线/);
  assert.match(card, /重新定位文件/);
  assert.match(card, /稍后再说/);
});

test('Stage 4A：侧栏三段导航（单一项的「原文」分组已并入「核对」）', () => {
  assert.deepEqual(
    NAV_GROUPS.map((group) => group.label),
    ['准备', '核对', '交付'],
  );
  const reviewGroup = NAV_GROUPS.find((group) => group.label === '核对');
  assert.deepEqual(
    reviewGroup.items.map((item) => item.view),
    ['review', 'dual', 'polish'],
  );
  const sidebar = src('components/Sidebar.svelte');
  // 计数与快捷键同槽右对齐：两者在同一个右侧元信息轨里同格叠加，不再 if/else 互斥或隐形占宽
  assert.match(sidebar, /class="sb-meta"/);
  assert.match(sidebar, /class="sb-count"[\s\S]*class="sb-key"/);
  assert.doesNotMatch(sidebar, /\{:else\}\s*<kbd class="sb-key"/);
  assert.match(sidebar, /grid-area:\s*1\s*\/\s*1/);
  assert.match(sidebar, /class:has-key=\{Boolean\(keyOf\(item\.view\)\)\}/);
  assert.match(sidebar, /\.sb-item\.has-key:hover \.sb-count/);
});

test('Stage 4A：标题栏只留全局动作，页面级操作回到核对台页头', () => {
  const toolbar = src('components/Toolbar.svelte');
  // 全局工具组仍在
  for (const needle of ['ariaLabel="撤回"', 'ariaLabel="重做"', '<HistoryPopover', 'ariaLabel="偏好设置"']) {
    assert.ok(toolbar.includes(needle), `标题栏缺少全局动作：${needle}`);
  }
  const histPop = src('components/HistoryPopover.svelte');
  assert.ok(histPop.includes('ariaLabel="历史与存档"'), '历史弹窗缺少触发器：ariaLabel="历史与存档"');
  // 页面级操作全部迁出标题栏
  for (const gone of ['EngineSwitch', 'PunctCleanPanel', 'data-punct-trigger', 'proxy-state', 'proxy-chip', 'openFillerPanel', 'openMonitorPanel', "setView('export')"]) {
    assert.equal(toolbar.includes(gone), false, `标题栏不应再承载页面级内容：${gone}`);
  }
  const header = src('components/review/ReviewHeader.svelte');
  for (const needle of ['EngineSwitch', 'PunctCleanPanel', 'data-punct-trigger', 'proxy-state', 'openFillerPanel', 'openMonitorPanel', "setView('export')"]) {
    assert.ok(header.includes(needle), `核对台页头缺少：${needle}`);
  }
});
