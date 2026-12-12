/**
 * 视频停滞看门狗（C2 §2.4.2 治 A/B）。
 *
 * 锁死六件事：
 *   1. **双轨判活**：「字幕在走、画面不动」（currentTime 涨、totalVideoFrames 不动）必须判停滞；
 *   2. 单轨（纯音频 / 封面图）只看 currentTime，不能因为没帧数就误判；
 *   3. 分级恢复 nudge → reload → give-up，reload 必须带回 {t, playing, rate}；
 *   4. 暂停 / 播完 / 后台一律复位且**绝不 reload**（后台听声音不能被 reload 打断）；
 *   5. seeking 宽限 4s、readyState<2 宽限 6s 内不动作；
 *   6. nudge 目标夹紧 [0, duration]，片尾 < 0.1s 时改为后退一帧。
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

test('双轨判活：字幕在走、画面帧数不动 → 1.5s 后 nudge', () => {
  const rows = [];
  for (let i = 0; i <= 6; i += 1) {
    rows.push(sample({ now: i * 500, currentTime: i * 0.5, videoFrames: 100 }));
  }
  const { actions } = feed(createVideoHealthState(), rows);
  // i=0 建基线，i=1 起判停滞；stallSince=500，i=4（2000ms）时满 1500ms
  assert.deepEqual(actions, ['none', 'none', 'none', 'none', 'nudge', 'none', 'none']);
});

test('画面与时间都停住：nudge → reload（带恢复点）→ 两次无效后 give-up', () => {
  const rows = [];
  for (let i = 0; i <= 40; i += 1) {
    rows.push(sample({ now: i * 500, currentTime: 10, videoFrames: 100, playbackRate: 1.5 }));
  }
  const { actions, state } = feed(createVideoHealthState(), rows);
  assert.equal(actions.filter((a) => a === 'nudge').length >= 1, true, '必须先 nudge');
  const firstReload = actions.indexOf('reload');
  assert.ok(firstReload > 0, 'nudge 之后才 reload');
  assert.equal(actions.filter((a) => a === 'reload').length, VIDEO_HEALTH_THRESHOLDS.maxReloads);
  assert.equal(actions.filter((a) => a === 'give-up').length, 1, 'give-up 只发一次');
  assert.equal(state.stage, 'gaveup');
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
    sample({ now: 3000, currentTime: 10, videoFrames: 100, playbackRate: 1.75 }),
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

test('暂停 / 播完 / 后台：一律 none 并复位，绝不 reload', () => {
  const stalled = {
    ...createVideoHealthState(),
    lastAt: 0,
    lastTime: 10,
    lastFrames: 100,
    stallSince: 0,
    stage: 'nudged',
    reloads: 1,
  };
  for (const patch of [{ paused: true }, { ended: true }, { hidden: true }]) {
    const res = assessVideoHealth(stalled, sample({ now: 9000, currentTime: 10, videoFrames: 100, ...patch }));
    assert.equal(res.action, 'none', `${JSON.stringify(patch)} 不许触发恢复动作`);
    assert.equal(res.state.stage, 'ok');
    assert.equal(res.state.reloads, 0);
    assert.equal(res.state.resume, null);
  }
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
  for (let i = 0; i <= 20; i += 1) {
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

test('nudge 目标夹紧在 [0, duration]；片尾 < 0.1s 改为后退一帧', () => {
  function nudgeAt(currentTime, duration) {
    const state = {
      ...createVideoHealthState(),
      lastAt: 0,
      lastTime: currentTime,
      lastFrames: 100,
      stallSince: 100, // 已经停滞 1.9s（now=2000）
    };
    const res = assessVideoHealth(
      state,
      sample({ now: 2000, currentTime, videoFrames: 100, duration }),
    );
    assert.equal(res.action, 'nudge');
    return res.state.nudgeTarget;
  }
  assert.ok(Math.abs(nudgeAt(10, 100) - 10.04) < 1e-9, '常规：往前推 40ms');
  assert.equal(nudgeAt(9.95, 10), 9.91, '片尾：往后推会被夹住，改成退一帧');
  assert.equal(nudgeAt(100, 10), 10, '越界：夹到 duration');
  assert.equal(nudgeAt(0, 0), 0.04, '时长未知时不做上界夹紧');
});

test('单轨（纯音频 / 封面图）：只看 currentTime，没有帧数也不误判', () => {
  const rows = [];
  for (let i = 0; i <= 8; i += 1) {
    rows.push(sample({ now: i * 500, currentTime: i * 0.5, videoFrames: undefined, hasVideo: false }));
  }
  const { actions } = feed(createVideoHealthState(), rows);
  assert.deepEqual(actions.filter((a) => a !== 'none'), []);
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
