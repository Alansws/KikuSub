/**
 * 全工作流长任务 → Dock 双胶囊统一选择器的纯逻辑单测。
 *
 * 钉死三件事：
 * 1. 8 级优先级与互斥回退（高优先级任务在跑时不被低优先级覆盖）；
 * 2. 后台暂停轮询时（activeJob 为 null），app.job / ai / script-align 等仍能透传实时 ETA；
 * 3. 11 类任务终态通知标题非空且准确。
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  applyJobProgress,
  dockCompletionMessage,
  selectActiveDockTask,
} from '../renderer/src/lib/dockTask.ts';

function baseInputs(overrides = {}) {
  return {
    exporter: { running: false, paused: false, progress: 0, stage: '', run: { percentFloat: 0, etaS: null } },
    job: null,
    ai: { generating: false, kind: 'polish', progress: 0, progressPct: 0, etaS: null, stage: '' },
    scriptAlign: { running: false, percent: 0, percentFloat: 0, etaS: null, stage: '' },
    secondOpinion: { status: 'idle', ratio: 0, etaS: null, stage: '' },
    download: null,
    activeLocalBatch: null,
    activeJob: null,
    ...overrides,
  };
}

function activeJob(overrides = {}) {
  return {
    id: 'job-1',
    kind: 'proxy',
    status: 'running',
    percent: 34,
    progress_pct: 34.0,
    eta_s: 84,
    stage: '正在压制 480p 流畅监看代理…',
    ...overrides,
  };
}

test('所有任务空闲时返回 null', () => {
  assert.equal(selectActiveDockTask(baseInputs()), null);
});

test('优先级 1：export 压过 app.job / ai / download / 外部任务', () => {
  const task = selectActiveDockTask(
    baseInputs({
      exporter: {
        running: true,
        paused: true,
        stage: '视频编码',
        run: { percentFloat: 93.72, etaS: 22 },
      },
      job: activeJob(),
      ai: { generating: true, kind: 'translate', progress: 50, progressPct: 50.5, etaS: 12 },
      download: { key: 'qwen', percent: 20, etaS: 30, status: 'running' },
      activeJob: activeJob({ id: 'cli-1', kind: 'transcribe' }),
    }),
  );
  assert.deepEqual(task, {
    source: 'export',
    id: 'export',
    percentFloat: 93.72,
    etaS: 22,
    paused: true,
    stage: '视频编码',
  });
});

test('优先级 2：app.job 按 kind 映射来源并优先使用 progress_pct 与 job.eta_s', () => {
  for (const [kind, source] of [
    ['proxy', 'proxy'],
    ['dual', 'dual'],
    ['transcribe', 'transcribe'],
    ['script-align', 'script-align'],
  ]) {
    const task = selectActiveDockTask(
      baseInputs({
        job: activeJob({ kind, status: 'running', percent: 34, progress_pct: 34.0, eta_s: 84 }),
        ai: { generating: true, kind: 'polish', progress: 10, progressPct: 10, etaS: 5 },
        scriptAlign: { running: false, percent: 10, percentFloat: 10, etaS: 5 },
        secondOpinion: { status: 'running', ratio: 0.1, etaS: 5 },
        download: { key: 'qwen', percent: 10, etaS: 5, status: 'running' },
        activeLocalBatch: activeJob({ id: 'batch-1', status: 'running' }),
        activeJob: activeJob({ id: 'cli-1', kind: 'transcribe' }),
      }),
    );
    assert.equal(task?.source, source);
    assert.equal(task?.id, 'job-1');
    assert.equal(task?.percentFloat, 34);
    assert.equal(task?.etaS, 84);
    assert.equal(task?.paused, false);
  }
});

test('优先级 2：app.job 的 paused 状态映射为 paused 快照', () => {
  const task = selectActiveDockTask(
    baseInputs({ job: activeJob({ status: 'paused', percent: 50, progress_pct: 50.4, eta_s: 10 }) }),
  );
  assert.equal(task?.paused, true);
  assert.equal(task?.percentFloat, 50.4);
});

test('后台 ETA 透传：workspaceSync.activeJob 为 null 时仍从 app.job.eta_s 读到实时 ETA', () => {
  const task = selectActiveDockTask(
    baseInputs({
      job: activeJob({ kind: 'proxy', progress_pct: 42.5, eta_s: 66 }),
      activeJob: null,
    }),
  );
  assert.equal(task?.source, 'proxy');
  assert.equal(task?.etaS, 66);
  assert.equal(task?.percentFloat, 42.5);

  const transcribe = selectActiveDockTask(
    baseInputs({
      job: activeJob({ kind: 'transcribe', progress_pct: 61.2, eta_s: 18 }),
      activeJob: null,
    }),
  );
  assert.equal(transcribe?.source, 'transcribe');
  assert.equal(transcribe?.etaS, 18);
});

test('app.job(kind=script-align) 活跃时优先取 scriptAlign 状态机的实时进度与 ETA', () => {
  const task = selectActiveDockTask(
    baseInputs({
      job: activeJob({ id: 'align-1', kind: 'script-align', percent: 0, progress_pct: undefined, eta_s: null }),
      scriptAlign: { running: true, percent: 30, percentFloat: 30.6, etaS: 15, stage: '对齐中' },
    }),
  );
  assert.equal(task?.source, 'script-align');
  assert.equal(task?.id, 'align-1');
  assert.equal(task?.percentFloat, 30.6);
  assert.equal(task?.etaS, 15);
  assert.equal(task?.stage, '对齐中');
});

test('app.job 缺 eta_s 时回退到同 id 的 activeJob.eta_s', () => {
  const task = selectActiveDockTask(
    baseInputs({
      job: activeJob({ id: 'job-9', kind: 'dual', eta_s: null }),
      activeJob: activeJob({ id: 'job-9', kind: 'dual', eta_s: 33 }),
    }),
  );
  assert.equal(task?.source, 'dual');
  assert.equal(task?.etaS, 33);
});

test('优先级 3：ai.generating 区分 ai-polish / ai-translate 并优先 progressPct', () => {
  const polish = selectActiveDockTask(
    baseInputs({ ai: { generating: true, kind: 'polish', progress: 40, progressPct: 41.7, etaS: 12, stage: '润色中' } }),
  );
  assert.deepEqual(polish, {
    source: 'ai-polish',
    id: 'ai-polish',
    percentFloat: 41.7,
    etaS: 12,
    paused: false,
    stage: '润色中',
  });

  const translate = selectActiveDockTask(
    baseInputs({ ai: { generating: true, kind: 'translate', progress: 20, progressPct: 0, etaS: 9 } }),
  );
  assert.equal(translate?.source, 'ai-translate');
  assert.equal(translate?.percentFloat, 20);
  assert.equal(translate?.etaS, 9);
});

test('优先级 4/5/6/7：script-align > compare > download > local-batch', () => {
  const script = selectActiveDockTask(
    baseInputs({
      scriptAlign: { running: true, percent: 30, percentFloat: 30.6, etaS: 15, stage: '对齐中' },
      secondOpinion: { status: 'running', ratio: 0.2, etaS: 8 },
      download: { key: 'qwen', percent: 25, etaS: 20, status: 'running' },
      activeLocalBatch: activeJob({ id: 'batch-1', percent: 12, eta_s: 40 }),
    }),
  );
  assert.equal(script?.source, 'script-align');
  assert.equal(script?.percentFloat, 30.6);
  assert.equal(script?.etaS, 15);

  const compare = selectActiveDockTask(
    baseInputs({
      secondOpinion: { status: 'running', ratio: 0.42, etaS: 8, stage: '复核中' },
      download: { key: 'qwen', percent: 25, etaS: 20, status: 'running' },
      activeLocalBatch: activeJob({ id: 'batch-1', percent: 12, eta_s: 40 }),
    }),
  );
  assert.equal(compare?.source, 'compare');
  assert.equal(compare?.percentFloat, 42);
  assert.equal(compare?.etaS, 8);

  const download = selectActiveDockTask(
    baseInputs({
      download: { key: 'qwen', label: 'Qwen3', percent: 25, etaS: 20, status: 'running', stage: '下载中' },
      activeLocalBatch: activeJob({ id: 'batch-1', percent: 12, eta_s: 40 }),
    }),
  );
  assert.equal(download?.source, 'download');
  assert.equal(download?.id, 'download:qwen');
  assert.equal(download?.etaS, 20);

  const batch = selectActiveDockTask(
    baseInputs({ activeLocalBatch: activeJob({ id: 'batch-1', kind: 'local_translate', percent: 12, eta_s: 40 }) }),
  );
  assert.equal(batch?.source, 'local-batch');
  assert.equal(batch?.id, 'batch-1');
  assert.equal(batch?.percentFloat, 12);
  assert.equal(batch?.etaS, 40);
});

test('优先级 8：外部 CLI 任务兜底，且不重复显示已结束的同一 GUI 任务', () => {
  const external = selectActiveDockTask(
    baseInputs({
      activeJob: activeJob({ id: 'cli-7', kind: 'transcribe', percent: 55, eta_s: 21 }),
    }),
  );
  assert.equal(external?.source, 'external');
  assert.equal(external?.id, 'cli-7');
  assert.equal(external?.etaS, 21);

  const stale = selectActiveDockTask(
    baseInputs({
      job: activeJob({ id: 'job-1', status: 'done', percent: 100, eta_s: 0 }),
      activeJob: activeJob({ id: 'job-1', kind: 'proxy', status: 'running', percent: 99, eta_s: 1 }),
    }),
  );
  assert.equal(stale, null);
});

test('applyJobProgress 合并 WS progress 帧：eta_s / progress_pct 优先事件顶层', () => {
  const base = activeJob({ id: 'job-1', kind: 'proxy', percent: 10, progress_pct: 10, eta_s: null });
  const next = applyJobProgress(base, {
    percent: 34,
    job_percent: 34,
    ratio: 0.34,
    progress_pct: 34.56,
    eta_s: 84.5,
    stage: '压制中',
  });
  assert.equal(next.percent, 34);
  assert.equal(next.progress_pct, 34.56);
  assert.equal(next.eta_s, 84.5);
  assert.equal(next.stage, '压制中');
  // 事件没有顶层 eta_s 时回退到事件附带的 job 快照
  const fromJob = applyJobProgress(base, { percent: 20, job: { eta_s: 66 } });
  assert.equal(fromJob.eta_s, 66);
  // 都没有时保留旧值（不把已有 ETA 清空）
  const kept = applyJobProgress({ ...base, eta_s: 12 }, { percent: 15 });
  assert.equal(kept.eta_s, 12);
});

test('终态通知标题：全部 11 类任务非空且准确', () => {
  const doneTitles = {
    export: '成片导出完成',
    transcribe: '转写完成',
    dual: '双引擎转写完成',
    proxy: '代理压制完成',
    'ai-polish': 'AI 润色完成',
    'ai-translate': 'AI 翻译完成',
    download: '模型下载完成',
    'script-align': '台本对齐完成',
    compare: '双引擎复核完成',
    'local-batch': '本地批处理完成',
    external: '后台任务完成',
  };
  for (const [source, title] of Object.entries(doneTitles)) {
    const copy = dockCompletionMessage(source, 'done', { body: '结果' });
    assert.equal(copy.title, title);
    assert.equal(copy.body, '结果');
    assert.ok(dockCompletionMessage(source, 'error', { error: '炸了' }).title.length > 0);
    assert.equal(dockCompletionMessage(source, 'error', { error: '炸了' }).body, '炸了');
    assert.match(dockCompletionMessage(source, 'cancelled').title, /已取消$/);
  }
  assert.equal(dockCompletionMessage('external', 'done', { kind: 'transcribe' }).title, '转写完成');
  assert.equal(dockCompletionMessage('external', 'error', { kind: 'export' }).title, '成片导出失败');
});

test('silentFinish 透传：局部任务 / compare 为 true，整片转写为 false', () => {
  const partialJob = selectActiveDockTask(
    baseInputs({
      job: activeJob({ id: 'job-p', kind: 'transcribe', silent_finish: true }),
    }),
  );
  assert.equal(partialJob?.silentFinish, true);

  const partialExternal = selectActiveDockTask(
    baseInputs({
      activeJob: activeJob({ id: 'cli-p', kind: 'transcribe', silent_finish: true }),
    }),
  );
  assert.equal(partialExternal?.silentFinish, true);

  const compare = selectActiveDockTask(
    baseInputs({
      secondOpinion: { status: 'running', ratio: 0.5, etaS: 4 },
    }),
  );
  assert.equal(compare?.silentFinish, true);

  const fullJob = selectActiveDockTask(
    baseInputs({
      job: activeJob({ id: 'job-f', kind: 'transcribe', silent_finish: false }),
    }),
  );
  assert.equal(fullJob?.silentFinish, false);
});
