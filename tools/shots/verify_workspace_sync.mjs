#!/usr/bin/env node
/**
 * 工作区实时同步回归（Phase 0 · Step 0.3）：
 *
 * 验证：
 *   1. 外部 CLI 带着 `X-Kikusub-Actor: cli` 修改字幕后，前端 3 秒内自动同步渲染；
 *   2. 底栏展示轻量「Agent 动态」提示条（含摘要与 ⌘Z 可撤回），不弹窗不抢焦点；
 *   3. 外部切换 `sensitive` 模式后，底栏自动显示「敏感隔离」徽标；
 *   4. 用户正在文本框编辑时，外部并发改字幕不覆盖用户输入，底栏弹出非阻塞「外部已更新 · 刷新」按钮，
 *      点击后立即拉齐最新字幕；
 *   5. 章节覆盖率是字幕的派生量：外部把一条字幕挪进原本空的章节窗口后，
 *      章节徽标 3 秒内自己从「0 句」变成「1 句」（问题一回归，2026-12-12）。
 *
 * 全程走 `--screenshot` 静默路径（透明窗口取帧），严守无窗口铁律。
 */

import { execFileSync, spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-workspace-sync');
const OUT = path.join(BASE, 'out');
const DATA = path.join(BASE, 'data');
const MEDIA = path.join(BASE, 'media.mp4');
const SHOT = path.join(BASE, 'workspace-sync.png');

const CUES = [
  { start: 0.2, end: 1.8, text: 'おはようございます' },
  { start: 4.0, end: 6.0, text: '今日はいい天気ですね' },
  { start: 8.0, end: 10.0, text: 'また明日' },
];

/**
 * 问题一（章节覆盖率）的夹具：第 1 章刻意落在两条字幕之间的空档（2.2–3.8，0 句），
 * 第 2 章盖住第 2 条字幕（1 句）。后面把第 1 条字幕的时间挪进第 1 章，
 * 徽标必须自己从「0 句」变成「1 句」。
 */
const CHAPTERS = [
  { id: 'seed-ch-1', start: 2.2, end: 3.8, title: '空章节' },
  { id: 'seed-ch-2', start: 4.0, end: 6.2, title: '有字幕的章节' },
];

const EVAL = String.raw`
  (async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const waitFor = async (fn, ms = 3000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) {
        const val = fn();
        if (val) return { ok: true, elapsedMs: Date.now() - t0, val };
        await sleep(80);
      }
      return { ok: false, elapsedMs: Date.now() - t0, val: null };
    };
    const out = {};
    const sidecar = await window.kikusub.getSidecar();
    if (!sidecar?.port) return { error: 'no sidecar' };
    const sid = localStorage.getItem('kikusub.sid') || '';
    const headers = {
      Authorization: 'Bearer ' + sidecar.token,
      'X-Kikusub-Session': sid,
      'X-Kikusub-Actor': 'cli',
      'Content-Type': 'application/json',
    };
    const base = 'http://127.0.0.1:' + sidecar.port;

    // 确认核对台已渲染初始 3 条字幕
    const ready = await waitFor(
      () => [...document.querySelectorAll('.row .c-text')].some((el) => el.textContent?.includes('おはようございます')),
      6000,
    );
    out.initialReady = ready.ok;

    // 1) 外部 CLI 修改第 1 条字幕：断言 3 秒内自动同步渲染 + 底栏展示 Agent 动态
    const patchRes = await fetch(base + '/api/cues/0', {
      method: 'PATCH',
      headers,
      body: JSON.stringify({ text: 'おはようございます（Agent同步）', label: '修补第 1 句' }),
    });
    out.patchStatus = patchRes.status;

    const synced = await waitFor(() => {
      const texts = [...document.querySelectorAll('.row .c-text')].map((el) => el.textContent?.trim() || '');
      return texts.includes('おはようございます（Agent同步）') ? texts : null;
    }, 3000);
    out.syncedIn3s = synced.ok;
    out.syncElapsedMs = synced.elapsedMs;

    const actChip = await waitFor(
      () => document.querySelector('.statusbar .st-action.activity')?.textContent?.trim() || '',
      2000,
    );
    out.activityText = actChip.val || '';

    // 2) 外部切换 sensitive 模式：底栏自动出现「敏感隔离」徽标
    const modeRes = await fetch(base + '/api/session/mode', {
      method: 'POST',
      headers,
      body: JSON.stringify({ mode: 'sensitive', remember: true }),
    });
    out.modeStatus = modeRes.status;
    const badge = await waitFor(
      () =>
        document.querySelector('.statusbar .ui-badge.ui-badge-warn')?.textContent?.trim() || '',
      3000,
    );
    out.sensitiveBadge = badge.val || '';

    // 3) 模拟用户正在文本框内编辑：外部并发改第 2 句时，不覆盖输入、底栏出非阻塞刷新按钮
    const textarea = document.querySelector('textarea.cue-text') || document.querySelector('.inspector textarea');
    if (textarea) {
      textarea.focus();
      textarea.value = '用户未保存草稿';
      out.focusedTag = document.activeElement?.tagName || '';
      const patch2 = await fetch(base + '/api/cues/1', {
        method: 'PATCH',
        headers,
        body: JSON.stringify({ text: '外部并发改写第 2 句', label: '更新第 2 句' }),
      });
      out.patch2Status = patch2.status;

      const deferred = await waitFor(
        () => document.querySelector('.statusbar .st-action.warn')?.textContent?.trim() || '',
        3000,
      );
      out.deferredButtonText = deferred.val || '';
      out.preservedDraft = textarea.value;

      // 点刷新按钮立即拉齐
      const btn = document.querySelector('.statusbar .st-action.warn');
      if (btn) btn.click();
      const flushed = await waitFor(() => {
        const texts = [...document.querySelectorAll('.row .c-text')].map((el) => el.textContent?.trim() || '');
        return texts.includes('外部并发改写第 2 句') ? texts : null;
      }, 3000);
      out.flushedOk = flushed.ok;
    } else {
      out.noTextarea = true;
    }

    // 4) 章节覆盖率随字幕刷新（问题一回归）：把第 1 条字幕的时间挪进「空章节」的窗口，
    //    徽标必须在 3 秒内自己从「0 句」变成「1 句」——覆盖率是后端按当前字幕现算的，
    //    但章节修订号并不动，修好之前这里永远停在「0 句」。
    document.activeElement?.blur?.();
    await sleep(200);
    const tab = [...document.querySelectorAll('.insp-tab')].find((el) =>
      (el.textContent || '').trim().startsWith('章节'),
    );
    tab?.click();
    await sleep(400);
    const chapterPills = () =>
      [...document.querySelectorAll('.chapters-panel .item')].map((item) => {
        const badge = item.querySelector('.pill.neutral');
        const m = (badge?.textContent || '').match(/(\d+)\s*句/);
        return {
          title: (item.querySelector('.t')?.textContent || '').trim(),
          cues: m ? Number(m[1]) : null,
        };
      });
    out.chaptersTabFound = Boolean(tab);
    out.chapterPillsBefore = chapterPills();
    const moveRes = await fetch(base + '/api/cues/0', {
      method: 'PATCH',
      headers,
      body: JSON.stringify({ start: 2.4, end: 3.6, label: '把第 1 句移进空章节' }),
    });
    out.moveStatus = moveRes.status;
    const grew = await waitFor(() => {
      const first = chapterPills()[0];
      return first && first.cues === 1 ? first : null;
    }, 3000);
    out.coverageElapsedMs = grew.elapsedMs;
    out.chapterPillsAfter = grew.val || chapterPills()[0] || null;

    return out;
  })()
`;

function ensureMedia() {
  if (fs.existsSync(MEDIA)) return;
  fs.mkdirSync(BASE, { recursive: true });
  execFileSync(
    'ffmpeg',
    [
      '-hide_banner',
      '-loglevel',
      'error',
      '-f',
      'lavfi',
      '-i',
      'testsrc=size=320x180:rate=15:duration=12',
      '-f',
      'lavfi',
      '-i',
      'sine=frequency=440:duration=12',
      '-shortest',
      '-c:v',
      'libx264',
      '-pix_fmt',
      'yuv420p',
      '-c:a',
      'aac',
      '-y',
      MEDIA,
    ],
    { stdio: 'ignore' },
  );
}

function seed() {
  const file = path.join(BASE, 'seed.json');
  fs.writeFileSync(
    file,
    JSON.stringify({
      mediaPath: MEDIA,
      cues: CUES,
      chapters: CHAPTERS,
      view: 'review',
    }),
  );
  return file;
}

function run() {
  fs.rmSync(OUT, { recursive: true, force: true });
  fs.mkdirSync(OUT, { recursive: true });
  fs.rmSync(DATA, { recursive: true, force: true });
  fs.mkdirSync(DATA, { recursive: true });
  const profile = path.join(BASE, 'profile');
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });

  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '')
    .split(/\s+/)
    .filter(Boolean);
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '3000',
    KIKUSUB_OUTPUT_DIR: path.join(DATA, 'outputs'),
    KIKUSUB_SETTINGS_PATH: path.join(DATA, 'settings.json'),
    KIKUSUB_PREFERENCES_PATH: path.join(DATA, 'preferences.json'),
    KIKUSUB_DEV_SEED: seed(),
    KIKUSUB_DEV_EVAL: EVAL,
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;

  return new Promise((resolve, reject) => {
    const child = spawn(
      'npx',
      ['electron', '.', `--user-data-dir=${profile}`, `--screenshot=${SHOT}`, ...extra],
      { cwd: path.join(ROOT, 'desktop'), env },
    );
    let stdout = '';
    let stderr = '';
    child.stdout.on('data', (chunk) => {
      stdout += chunk.toString();
    });
    child.stderr.on('data', (chunk) => {
      stderr += chunk.toString();
    });
    const timer = setTimeout(() => {
      child.kill('SIGKILL');
      reject(new Error('electron 超时'));
    }, 180_000);
    child.on('exit', (code) => {
      clearTimeout(timer);
      const line = stdout
        .split('\n')
        .filter((row) => row.startsWith('[eval]'))
        .pop();
      if (!line) {
        reject(new Error(`渲染进程没有回传结果（exit=${code}）\n${stderr.slice(-800)}`));
        return;
      }
      try {
        resolve(JSON.parse(line.slice('[eval] '.length)));
      } catch (err) {
        reject(new Error(`无法解析 eval 结果：${err.message}`));
      }
    });
  });
}

const failures = [];
function check(name, condition, detail) {
  if (condition) console.log(`  ✓ ${name}`);
  else {
    failures.push(name);
    console.error(`  ✗ ${name}${detail ? ` → ${detail}` : ''}`);
  }
}

async function main() {
  ensureMedia();
  const data = await run();
  console.log(JSON.stringify(data));
  check('核对台初始字幕渲染完成', data.initialReady === true);
  check('外部 CLI 修改字幕成功', data.patchStatus === 200, String(data.patchStatus));
  check(
    `外部改字幕 3 秒内自动同步渲染（耗时 ${data.syncElapsedMs}ms）`,
    data.syncedIn3s === true && data.syncElapsedMs <= 3000,
    `${data.syncElapsedMs}ms`,
  );
  check(
    '底栏展示 Agent 动态提示与可撤回提示',
    /修补第 1 句/.test(data.activityText || '') && /⌘Z/.test(data.activityText || ''),
    data.activityText,
  );
  check('底栏展示敏感隔离徽标', data.sensitiveBadge === '敏感隔离', data.sensitiveBadge);
  check(
    '输入编辑态不强行覆盖草稿且出现非阻塞刷新提示',
    !data.noTextarea &&
      data.preservedDraft === '用户未保存草稿' &&
      /刷新/.test(data.deferredButtonText || ''),
    JSON.stringify({
      noTextarea: data.noTextarea,
      preservedDraft: data.preservedDraft,
      deferredButtonText: data.deferredButtonText,
    }),
  );
  check('点击非阻塞刷新提示后立即同步最新字幕', data.flushedOk === true);
  check(
    '章节页签可打开且空章节初始显示 0 句',
    data.chaptersTabFound === true && data.chapterPillsBefore?.[0]?.cues === 0,
    JSON.stringify({ tab: data.chaptersTabFound, before: data.chapterPillsBefore }),
  );
  check('外部改字幕时间成功', data.moveStatus === 200, String(data.moveStatus));
  check(
    `字幕进章节后 3 秒内徽标 0 句 → 1 句（耗时 ${data.coverageElapsedMs}ms）`,
    data.chapterPillsAfter?.cues === 1 && data.coverageElapsedMs <= 3000,
    JSON.stringify({ after: data.chapterPillsAfter, ms: data.coverageElapsedMs }),
  );

  if (fs.existsSync(SHOT)) console.log(`\n截图：${SHOT}`);
  if (failures.length) {
    console.error(`\n${failures.length} 项失败`);
    process.exit(1);
  }
  console.log('\n全部通过');
}

main().catch((err) => {
  console.error(err.message);
  process.exit(1);
});
