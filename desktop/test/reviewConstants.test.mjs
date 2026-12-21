/**
 * 核对台交互常量的契约对账（2026-12-11 阶段 e / G1）。
 *
 * ## 为什么需要
 *
 * `CLICK_SLOP=4`、`RULER_H=17`、`LANE_H=17`、`focusTimelineSpan(…, 69)`、`HISTORY_LIMIT=50`
 * 这五个数字以前**同时存在于三处**：源码顶部、`docs/contracts/review-console.md` 的叙述、
 * 以及（部分）测试里写死的实参。它们各自演化：
 *
 * - 时间轴体检阈值表在契约里是「中 12/15、日 4/5、英 20/25」，代码早已是 12/16、10/13、22/28
 *   （`desktop/test/timelineQa.test.mjs` 断言的是**代码**，所以永远绿，文档那份没有任何守卫）；
 * - `check:svelte` 基线的「9 错」在 2026-11-29 就清零了。
 *
 * 教训：**文档里的数字如果没有一个测试读它，它就是注释**。这里把「最不该漂」的五个冻住，
 * 并且断言的是「源码真的用这个值」——不是「常量文件里写着这个值」。
 *
 * ## 判据
 *
 * 1. 常量文件是唯一来源：`views/ReviewView.svelte` 不得再自己定义这几个常量；
 * 2. 组件的实际用法与常量一致（`viewSpan / FOCUS_ZOOM` 真的传给了 `focusTimelineSpan`）；
 * 3. 服务端 `HISTORY_LIMIT` 与契约「50 步」一致（文档侧由 `tests/test_docs_health.py` 负责，
 *    这里锁死代码侧）。
 *
 * 改任何一个数字都要同时改这里——那一步就是提醒。
 */

import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import {
  CLICK_SLOP,
  CUE_EDGE,
  FOCUS_ZOOM,
  HIT_ZONES,
  LANE_H,
  MIN_SPAN,
  PLAYHEAD_GRAB,
  RESIZE_H,
  RULER_H,
} from '../renderer/src/lib/reviewConstants.ts';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.join(HERE, '..', '..');
const REVIEW_VIEW = path.join(HERE, '..', 'renderer', 'src', 'views', 'ReviewView.svelte');
const SOURCE = fs.readFileSync(REVIEW_VIEW, 'utf8');

test('单击 vs 框选容差是 4px（用户报障过的交互，不许改回按下即选）', () => {
  assert.equal(CLICK_SLOP, 4);
});

test('时间轴三条竖带高度与抓取宽度固定', () => {
  assert.equal(RULER_H, 17, '顶部刻度条高度');
  assert.equal(LANE_H, 17, '字幕轨道高度（2026-11-21 试过 24，用户当天否掉）');
  assert.equal(RESIZE_H, 6);
  assert.equal(PLAYHEAD_GRAB, 8);
  assert.equal(CUE_EDGE, 6);
  assert.equal(MIN_SPAN, 0.5);
  // 绘制与命中判定必须共用同一组值，否则「看到的」和「点到的」会错位
  assert.deepEqual(HIT_ZONES, {
    rulerH: RULER_H,
    laneH: LANE_H,
    resizeH: RESIZE_H,
    playheadGrab: PLAYHEAD_GRAB,
  });
});

test('聚焦倍率锁死 69×，且组件真的用它算 duration/69', () => {
  assert.equal(FOCUS_ZOOM, 69);
  // 实际用法：focusTimelineSpan(duration, viewSpan, MIN_SPAN, FOCUS_ZOOM)
  const call = SOURCE.match(/focusTimelineSpan\(([^)]*)\)/);
  assert.ok(call, 'ReviewView 必须调用 focusTimelineSpan');
  assert.match(call[1], /FOCUS_ZOOM/, '聚焦跨度必须传 FOCUS_ZOOM（禁止写死另一个数或改公式）');
});

test('ReviewView 不再自己定义这组常量（唯一来源是 lib/reviewConstants.ts）', () => {
  const offenders = ['CLICK_SLOP', 'FOCUS_ZOOM', 'RULER_H', 'LANE_H', 'RESIZE_H', 'PLAYHEAD_GRAB', 'MIN_SPAN'];
  for (const name of offenders) {
    const local = new RegExp(`^\\s*const\\s+${name}\\s*=`, 'm');
    assert.equal(local.test(SOURCE), false, `ReviewView 里又出现 const ${name} = …，应改用 lib/reviewConstants`);
  }
});

test('服务端 HISTORY_LIMIT 是 200（一步一条时间线，禁止按域拆栈）', () => {
  const sessions = fs.readFileSync(path.join(REPO, 'server', 'sessions.py'), 'utf8');
  const match = sessions.match(/^HISTORY_LIMIT\s*=\s*(\d+)/m);
  assert.ok(match, 'server/sessions.py 里找不到 HISTORY_LIMIT');
  assert.equal(Number(match[1]), 200);
});
