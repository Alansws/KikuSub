/**
 * 视频停滞看门狗（2026-12-13 Q3 · Audio-First 窄范围守护）。
 *
 * 锁死八件事：
 *   1. **双轨判活**：「字幕在走、画面不动」（currentTime 涨、totalVideoFrames 不动）2.5s 后触发无音频代价 nudge；
 *   2. **纯音频永不介入**（`hasVideo: false`）——无论停滞还是回跳，零 nudge / 零 reload；
 *   3. **封面图 / 关画面 / 失焦一律停表**（`visible: false` / `hidden: true`），零 nudge / 零 reload；
 *   4. **回跳自愈**（P-R1A）：播放中回跳 20s 再续播 10s，零 nudge / 零 reload；
 *   5. 分级恢复 nudge（2.5s）→ reload（2.5s，带回 `{t, playing, rate}`）→ 两次无效后 give-up；
 *   6. 暂停 / 播完 / 后台一律复位且绝不 reload；
 *   7. seeking 宽限 4s、readyState<2 宽限 6s 内不动作；
 *   8. 恢复健康后 reload 计数归零。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  VIDEO_HEALTH_THRESHOLDS,
  assessVideoHealth,
  createVideoHealthState,
} from '../renderer/src/lib/videoHealth.ts';

function sample(overrides = {}) {
  return {
    now: 0,
    paused: false,
    ended: false,
    seeking: false,
    readyState: 4,
    currentTime: 0,
    videoFrames: 0,
    hasVideo: true,
    hidden: false,
    visible: true,
    duration: 100,
    playbackRate: 1,
    ...overrides,
  };
}

/** 逐帧喂样本，返回每次的动作。 */
function feed(state, samples) {
  const actions = [];
  let s = state;
  for (const row of samples) {
    const res = assessVideoHealth(s, row);
    actions.push(res.action);
    s = res.state;
  }
  return { actions, state: s };
}

/** 每 500ms 一个样本，共 n 个，时间与帧数按 rate 推进。 */
function timeline({ n, stepMs = 500, tStep = 0.5, frameStep = 15, from = 0, patch = {} }) {
  const rows = [];
  for (let i = 0; i <= n; i += 1) {
    rows.push(
      sample({
        now: from + i * stepMs,
        currentTime: i * tStep,
        videoFrames: i * frameStep,
        ...patch,
      }),
    );
  }
  return rows;
}

test('正常播放（时间与帧数一起走）：一直 none', () => {
  const { actions, state } = feed(createVideoHealthState(), timeline({ n: 8 }));
  assert.deepEqual(
    actions.filter((a) => a !== 'none'),
    [],
  );
  assert.equal(state.reloads, 0);
});

test('双轨判活：字幕在走、画面帧数不动 → 2.5s 后 nudge（且标 reason=frames-frozen）', () => {
  const rows = [];
  for (let i = 0; i <= 8; i += 1) {
    rows.push(sample({ now: i * 500, currentTime: i * 0.5, videoFrames: 100 }));
  }
  const { actions, state } = feed(createVideoHealthState(), rows);
  // i=0 建基线，i=1（500ms）起判停滞；i=6（3000ms）满 2500ms 触发 nudge
  assert.deepEqual(actions, ['none', 'none', 'none', 'none', 'none', 'none', 'nudge', 'none', 'none']);
  assert.equal(state.reason, 'frames-frozen');
});

test('画面与时间都停住：nudge → reload（带恢复点）→ 两次无效后 give-up', () => {
  const rows = [];
  for (let i = 0; i <= 60; i += 1) {
    rows.push(sample({ now: i * 500, currentTime: 10, videoFrames: 100, playbackRate: 1.5 }));
  }
  const { actions, state } = feed(createVideoHealthState(), rows);
  assert.equal(actions.filter((a) => a === 'nudge').length >= 1, true, '必须先 nudge');
  const firstReload = actions.indexOf('reload');
  assert.ok(firstReload > 0, 'nudge 之后才 reload');
  assert.equal(actions.filter((a) => a === 'reload').length, VIDEO_HEALTH_THRESHOLDS.maxReloads);
  assert.equal(actions.filter((a) => a === 'give-up').length, 1, 'give-up 只发一次');
  assert.equal(state.stage, 'gaveup');
  assert.equal(state.reason, 'time-frozen');
});

test('reload 的恢复点记下 currentTime / 播放态 / 倍速', () => {
  const stalled = {
    ...createVideoHealthState(),
    lastAt: 0,
    lastTime: 10,
    lastFrames: 100,
    stallSince: 1000,
    stage: 'nudged',
  };
  const res = assessVideoHealth(
    stalled,
    sample({ now: 3500, currentTime: 10, videoFrames: 100, playbackRate: 1.75 }),
  );
  assert.equal(res.action, 'reload');
  assert.deepEqual(res.state.resume, { t: 10, playing: true, rate: 1.75 });
});

test('give-up 之后不再自动重试', () => {
  const gaveUp = {
    ...createVideoHealthState(),
    lastAt: 0,
    lastTime: 10,
    lastFrames: 100,
    stallSince: 0,
    stage: 'gaveup',
    reloads: 2,
  };
  const res = assessVideoHealth(gaveUp, sample({ now: 9000, currentTime: 10, videoFrames: 100 }));
  assert.equal(res.action, 'none');
});

test('暂停 / 播完 / 后台 / 纯音频 / 封面或关画面：一律 none 并复位，绝不 reload', () => {
  const stalled = {
    ...createVideoHealthState(),
    lastAt: 0,
    lastTime: 10,
    lastFrames: 100,
    stallSince: 0,
    stage: 'nudged',
    reloads: 1,
  };
  for (const patch of [
    { paused: true },
    { ended: true },
    { hidden: true },
    { hasVideo: false },
    { visible: false },
  ]) {
    const res = assessVideoHealth(
      stalled,
      sample({ now: 9000, currentTime: 10, videoFrames: 100, ...patch }),
    );
    assert.equal(res.action, 'none', `${JSON.stringify(patch)} 不许触发恢复动作`);
    assert.equal(res.state.stage, 'ok');
    assert.equal(res.state.reloads, 0);
    assert.equal(res.state.resume, null);
  }
});

test('P-R1A 回归：播放中回跳 20s 后连续播放 10s，零 nudge 零 reload（绝不毒化 lastTime）', () => {
  const rows = [];
  // 先正常播到 420s
  for (let i = 0; i <= 4; i += 1) {
    rows.push(sample({ now: i * 500, currentTime: 418 + i * 0.5, videoFrames: 1000 + i * 15, duration: 900 }));
  }
  // 用户点回 400s 听前文（本地 SSD seek < 20ms，轮询未采到 seeking=true），再连续播放 10s
  for (let j = 0; j <= 20; j += 1) {
    rows.push(
      sample({
        now: 2500 + j * 500,
        currentTime: 400 + j * 0.5,
        videoFrames: 1060 + j * 15,
        duration: 900,
      }),
    );
  }
  const { actions, state } = feed(createVideoHealthState(), rows);
  assert.deepEqual(
    actions.filter((a) => a !== 'none'),
    [],
    '回跳后流畅播放绝不能触发 nudge 或 reload',
  );
  assert.equal(state.reloads, 0);
  assert.equal(state.stage, 'ok');
});

test('P-R1B 回归：纯音频（hasVideo=false）即便回跳或卡住 15 秒也零 nudge 零 reload', () => {
  const rows = [];
  for (let i = 0; i <= 30; i += 1) {
    rows.push(
      sample({
        now: i * 500,
        currentTime: i < 5 ? 420 : 400,
        videoFrames: undefined,
        hasVideo: false,
        duration: 900,
      }),
    );
  }
  const { actions, state } = feed(createVideoHealthState(), rows);
  assert.deepEqual(
    actions.filter((a) => a !== 'none'),
    [],
  );
  assert.equal(state.reloads, 0);
});

test('P-R1C 回归：封面图 / 关画面（visible=false）帧数不涨 15 秒也零 nudge 零 reload', () => {
  const rows = [];
  for (let i = 0; i <= 30; i += 1) {
    rows.push(
      sample({
        now: i * 500,
        currentTime: 10 + i * 0.5,
        videoFrames: 100,
        hasVideo: true,
        visible: false,
      }),
    );
  }
  const { actions } = feed(createVideoHealthState(), rows);
  assert.deepEqual(
    actions.filter((a) => a !== 'none'),
    [],
  );
});

test('缓冲宽限：readyState < 2 六秒内只标 buffering，不判停滞', () => {
  const rows = [];
  for (let i = 0; i <= 11; i += 1) {
    rows.push(sample({ now: i * 500, currentTime: 10, videoFrames: 100, readyState: 1 }));
  }
  const { actions, state } = feed(createVideoHealthState(), rows);
  // 前 12 个样本都在 6s 宽限内（0..5500ms）
  assert.deepEqual(
    actions.slice(0, 12).filter((a) => a !== 'none'),
    [],
  );
  assert.equal(state.buffering, true, '宽限内要能把「缓冲中」传给 UI');
});

test('缓冲超过 6 秒仍不动：进入分级恢复', () => {
  const rows = [];
  for (let i = 0; i <= 25; i += 1) {
    rows.push(sample({ now: i * 500, currentTime: 10, videoFrames: 100, readyState: 1 }));
  }
  const { actions } = feed(createVideoHealthState(), rows);
  assert.ok(actions.includes('nudge'), '缓冲超宽限必须开始恢复');
});

test('seek 宽限 4 秒：seek 中不判停滞', () => {
  const rows = [];
  for (let i = 0; i <= 7; i += 1) {
    rows.push(sample({ now: i * 500, currentTime: 10, videoFrames: 100, seeking: true }));
  }
  const { actions } = feed(createVideoHealthState(), rows);
  assert.deepEqual(actions, new Array(8).fill('none'));
});

test('恢复健康后 reload 计数归零（下次停滞重新从 nudge 开始）', () => {
  const recovering = {
    ...createVideoHealthState(),
    lastAt: 0,
    lastTime: 10,
    lastFrames: 100,
    stallSince: 0,
    stage: 'reloaded',
    reloads: 2,
  };
  const res = assessVideoHealth(recovering, sample({ now: 500, currentTime: 10.6, videoFrames: 115 }));
  assert.equal(res.action, 'none');
  assert.equal(res.state.reloads, 0);
  assert.equal(res.state.stage, 'ok');
  assert.equal(res.state.resume, null);
});

test('首个样本只建基线：不能因为「还没有上一帧」就误判停滞', () => {
  const res = assessVideoHealth(createVideoHealthState(), sample({ now: 0, currentTime: 42, videoFrames: 7 }));
  assert.equal(res.action, 'none');
  assert.equal(res.state.lastFrames, 7);
});
