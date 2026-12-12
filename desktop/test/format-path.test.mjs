import assert from 'node:assert/strict';
import test from 'node:test';

import { formatDisplayPath, homeShortened } from '../renderer/src/lib/formatPath.ts';

/**
 * 路径展示口径（2026-12 前端设计规范 · §2.4 R6）。
 *
 * 三条断言各自对应一条规范：home 必须缩写（不暴露用户名）、超长必须中间省略
 * （不吃掉整行）、末两段必须保住（那是用户真正关心的 `models/engines`）。
 */
test('R6 home 目录缩写为 ~，不暴露用户名', () => {
  assert.equal(formatDisplayPath('/Users/sws/Downloads'), '~/Downloads');
  assert.equal(homeShortened('/Users/sws/Downloads/models'), '~/Downloads/models');
  assert.ok(!formatDisplayPath('/Users/sws/Downloads/models/engines').includes('sws'));
});

test('R6 超长路径中间省略，末两段保住', () => {
  assert.equal(
    formatDisplayPath('/Users/sws/Library/Application Support/KikuSub/models/engines'),
    '~/…/models/engines',
  );
  // 非 home 的绝对路径保留首段
  assert.equal(formatDisplayPath('/opt/kikusub/data/models/engines'), '/opt/…/models/engines');
});

test('R6 空值与边界不崩', () => {
  assert.equal(formatDisplayPath(''), '—');
  assert.equal(formatDisplayPath('   '), '—');
  assert.equal(formatDisplayPath('~/Downloads'), '~/Downloads');
  assert.equal(formatDisplayPath('/'), '/');
  // 尾斜杠要归一
  assert.equal(formatDisplayPath('/Users/sws/Downloads/'), '~/Downloads');
});

test('R6 keepTail 可调（末一段 vs 末两段）', () => {
  assert.equal(
    formatDisplayPath('/Users/sws/Library/Application Support/KikuSub/models', 1),
    '~/…/models',
  );
});
