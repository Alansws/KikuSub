#!/usr/bin/env node
/**
 * Wave 4（字体系统重构）的无窗口回归 + 取证。
 *
 * 守的是「后端把字体链改对了，界面上也真的用上了」——编译通过完全说明不了问题：
 *
 *   - **分组**：字体下拉必须按「内置中日全覆盖 / 内置日式风格（中文自动补全）/
 *     本机已安装字体」三组展示（`/api/export/styles` 的 `group` / `group_label`），
 *     选项文案带覆盖标签（`日语风格 · 中文自动补全` 这类），选到不可用字体要标明；
 *   - **提示**：选中日式特化字体时出现一行「中文缺字将自动补全」的克制说明；
 *   - **双语副行独立字体**：双语模式下多出「原文字体」一栏（默认「自动匹配」），
 *     改它之后监看里副行的 `font-family` 真的变成对应的后端 `css_stack`；
 *   - **监看 1:1**：主行的 `font-family` 是后端下发的整条 `css_stack`（不是本地静态表）。
 *
 * 走主进程 `--screenshot` 静默路径（透明窗口 + capturePage + app.exit），桌面上
 * 不会出现任何窗口。断言失败退出码非 0。
 *
 * 用法：
 *   node tools/shots/verify_export_fonts.mjs
 *   node tools/shots/verify_export_fonts.mjs --shots-only     # 只出图不跑断言
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const BASE = path.join(os.tmpdir(), 'kikusub-export-fonts');
const MEDIA = path.join(BASE, 'media.mp4');
// 取证图落在**仓库外**的工作区目录（与 `wave2-shots` 一致）：截图是交付物，
// 不该进 git（会让每次验证都产生一堆二进制 diff）。`KIKUSUB_SHOTS_DIR` 可覆盖。
const SHOTS = process.env.KIKUSUB_SHOTS_DIR || path.join(ROOT, '..', 'wave4-shots');

// 双语种子里的一句「真实会缺字」的中文 + 日文原文（BIZ UDGothic 缺 给/撸，缺 ♪♡）。
const SRC = '本当に、気持ちいいこと';
const ZH = '给撸起来！〜♪♡ 真的要射出来了';

const DURATION = 8;
const CUES = [
  { start: 0.4, end: 2.4, text: SRC },
  { start: 3.0, end: 5.0, text: 'もう戻らない' },
];
const TRANSLATIONS = [ZH, '再也回不去了'];

const sleepHelper = String.raw`
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const waitFor = async (fn, ms = 20000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) {
        const value = fn();
        if (value) return value;
        await sleep(80);
      }
      return null;
    };
    const text = (el) => (el?.textContent || '').replace(/\s+/g, ' ').trim();
    const sidebar = (label) =>
      [...document.querySelectorAll('.sb-item')].find((el) =>
        (el.getAttribute('aria-label') || '').startsWith(label),
      );
    const buttonByText = (root, needle) =>
      [...(root?.querySelectorAll('button') ?? [])].find((el) =>
        (el.textContent || '').includes(needle),
      );
    /** 把元素滚进「它自己所在的滚动容器」——scrollIntoView 在这些嵌套 overflow 里不生效。 */
    const scrollIntoScrollParent = (el, offset = 90) => {
      if (!el) return null;
      let node = el.parentElement;
      while (node && node !== document.body) {
        if (node.scrollHeight > node.clientHeight + 4) break;
        node = node.parentElement;
      }
      if (!node || node === document.body) return null;
      const box = el.getBoundingClientRect();
      const host = node.getBoundingClientRect();
      node.scrollTop += box.top - host.top - offset;
      return { top: Math.round(node.scrollTop), cls: String(node.className) };
    };
    const selectByLabel = (label) =>
      document.querySelector('.inspector-body select[aria-label="' + label + '"]');
    const setSelect = async (sel, value) => {
      sel.value = value;
      sel.dispatchEvent(new Event('change', { bubbles: true }));
      await sleep(320);
    };
    const optionTexts = (sel) => [...(sel?.options ?? [])].map((o) => text(o)).filter(Boolean);
    const groupTexts = (sel) => [...(sel?.querySelectorAll('optgroup') ?? [])].map((g) => g.label);
    const captionFont = (selector) => {
      const el = document.querySelector(selector);
      return el ? getComputedStyle(el).fontFamily : null;
    };
    /** 直接读监看叠层的内联变量，避开浏览器对 font-family 列表的规范化差异。 */
    const cssVar = (name) => {
      const el = document.querySelector('.live-caption');
      if (!el) return null;
      return el.style.getPropertyValue(name) || null;
    };
    /**
     * 定位播放头。走上排播放器的原生 timeupdate 事件（与用户点播放一致），
     * 比合成 PointerEvent 稳：波形上的拖选依赖 pointer capture，合成事件容易被丢。
     */
    const seekToSecond = async (seconds) => {
      const v = document.querySelector('video');
      if (!v) return false;
      v.currentTime = Math.max(0, Math.min(seconds, (v.duration || ${DURATION}) - 0.05));
      // 播一小段再暂停：让**真实的** timeupdate 驱动 playTime（Svelte 的
      // ontimomeupdate 属性绑定对合成 Event 有时不触发，实测 playTime 会停在 0）。
      const playBtn = document.querySelector('.tr-group .tr-btn.primary');
      if (playBtn) {
        playBtn.click();
        await sleep(560);
        playBtn.click();
        await sleep(260);
      }
      for (const el of document.querySelectorAll('video')) {
        el.dispatchEvent(new Event('timeupdate', { bubbles: true }));
      }
      await sleep(380);
      return Boolean(document.querySelector('.live-caption'));
    };
`;

/**
 * `state`：
 * - `panel`   = 停在样式面板（分组下拉 + 缺字提示 + 原文字体），主字体「日式放送」；
 * - monitor = 停在监看双语叠字，主字体「圆体」（↔ 筑紫丸黑，画面上一眼看出副行换了字体）。
 */
const STATE_PRIMARY = { panel: 'biz-ud', monitor: 'yuanti' };

function evalFor(state) {
  const primary = STATE_PRIMARY[state];
  return String.raw`
  (async () => {
${sleepHelper}
    try {
      await waitFor(() => document.querySelector('.app-shell, .sidebar, .sb-item'));
      await sleep(900);
      sidebar('导出')?.click();
      await waitFor(() => document.querySelector('.export-view'));
      await sleep(1400);

      // ---- 烧录 + 双语：样式面板与画面叠字才会同时出现 ----
      buttonByText(document.querySelector('.inspector-body'), '烧录硬字幕')?.click();
      await sleep(420);
      const trackSeg = document.querySelector('[aria-label="成片字幕轨"]');
      const trackBtn = (label) =>
        [...(trackSeg?.querySelectorAll('button') ?? [])].find((b) => text(b) === label);
      trackBtn('双语')?.click();
      await sleep(520);
      await seekToSecond(1.2);

      // 展开「字体 / 字重 / 描边 / 位置」折叠区
      const detail = document.querySelector('.detail-toggle');
      if (detail && detail.getAttribute('aria-expanded') !== 'true') {
        detail.click();
        await sleep(360);
      }
      // 首次定位时播放器可能还没就绪（第一帧还没解出来），这里再定位一次，
      // 保证后面读 live-caption 的字体变量时叠层真的在渲染。
      await seekToSecond(1.2);

      let scrolled = null;
      const fontSelect = selectByLabel('字幕字体');
      const groups = groupTexts(fontSelect);
      const fontOptions = optionTexts(fontSelect);
      const fontsOk = Boolean(fontSelect);

      // 主字体：panel 态用「日式放送」（讲缺字自动补全的故事），
      // monitor 态用「圆体」（圆体 ↔ 筑紫丸黑，画面上一眼看出副行是另一款字体）。
      const primaryKey = '${primary}';
      if ([...(fontSelect?.options ?? [])].some((o) => o.value === primaryKey)) {
        await setSelect(fontSelect, primaryKey);
      }
      const noteEl = document.querySelector('.font-note');
      const note = text(noteEl);
      await seekToSecond(1.2);
      const primaryStackVar = cssVar('font-family');
      const primaryComputed = captionFont('.live-caption');

      // 原文字体（双语）默认 auto → 副行字体必须来自后端 css_stack
      const secondarySelect = selectByLabel('双语原文字体');
      const secondaryOptions = optionTexts(secondarySelect);
      const secondaryAutoVar = cssVar('--caption-secondary-family');
      const secondaryComputed = captionFont('.live-caption span.secondary');

      // 证明 auto 配对是「活的」：临时换宋体再看副行（宋体 ↔ 日文明朝），然后换回来。
      let autoProbe = null;
      if ([...(fontSelect?.options ?? [])].some((o) => o.value === 'songti')) {
        await setSelect(fontSelect, 'songti');
        autoProbe = cssVar('--caption-secondary-family');
        await setSelect(fontSelect, primaryKey);
      }

      // 手动钉一款副行字体（挑一个非 auto 且可用的选项）
      let pinned = null;
      let pinnedVar = null;
      if (secondarySelect) {
        const candidate = [...secondarySelect.options].find(
          (o) => o.value !== 'auto' && !o.disabled,
        );
        if (candidate) {
          pinned = { value: candidate.value, label: text(candidate) };
          await setSelect(secondarySelect, candidate.value);
        }
      }
      pinnedVar = cssVar('--caption-secondary-family');
      // 截图前恢复「自动匹配」：这才是用户打开面板看到的默认态。
      if (secondarySelect && pinned) await setSelect(secondarySelect, 'auto');

      if ('${state}' === 'monitor') {
        // 折叠样式区，让截图聚焦画面上的双语叠字（副行独立字体）
        const detail2 = document.querySelector('.detail-toggle');
        if (detail2 && detail2.getAttribute('aria-expanded') === 'true') {
          detail2.click();
          await sleep(320);
        }
        document.querySelector('.inspector-body')?.scrollTo({ top: 0 });
        await seekToSecond(1.2);
      } else {
        // 把「字幕样式」整块滚进视野：截图要能一眼看到分组下拉 + 提示 + 原文字体
        const anchor = selectByLabel('字幕字体');
        scrolled = scrollIntoScrollParent(anchor, 120);
        await sleep(480);
      }

      const styleWarn = text(document.querySelector('.warn-text'));
      const rowLabels = [...document.querySelectorAll('.inspector-body .inset-row .label, .inspector-body .row-label')]
        .map((el) => text(el))
        .filter(Boolean);

      const videoEl = document.querySelector('video');
      return {
        ok: true,
        diagnostics: {
          hasVideo: Boolean(videoEl),
          currentTime: videoEl ? Number(videoEl.currentTime.toFixed(3)) : null,
          duration: videoEl ? Number((videoEl.duration || 0).toFixed(3)) : null,
          readyState: videoEl ? videoEl.readyState : null,
          paused: videoEl ? videoEl.paused : null,
          hasLiveCaption: Boolean(document.querySelector('.live-caption')),
          captionLineCount: document.querySelectorAll('.live-caption span').length,
          clock: text(document.querySelector('.tr-clock')),
          trackValue: (() => {
            const seg = document.querySelector('[aria-label="成片字幕轨"]');
            return text([...(seg?.querySelectorAll('button') ?? [])].find((b) =>
              b.getAttribute('aria-selected') === 'true' || b.getAttribute('aria-checked') === 'true',
            ));
          })(),
        },
        fontsOk,
        groups,
        fontOptions: fontOptions.slice(0, 40),
        optionCount: fontOptions.length,
        note,
        primaryStackVar,
        primaryComputed,
        secondaryOptions,
        secondaryAutoVar,
        secondaryComputed,
        autoProbe,
        scrolled,
        pinned,
        pinnedVar,
        styleWarn,
        rowLabels: rowLabels.slice(0, 40),
        captionText: text(document.querySelector('.live-caption')),
      };
    } catch (err) {
      return { ok: false, error: String(err && err.stack ? err.stack : err) };
    }
  })()
  `;
}

function ensureMedia() {
  fs.mkdirSync(BASE, { recursive: true });
  if (fs.existsSync(MEDIA)) return;
  execFileSync(
    'ffmpeg',
    [
      '-hide_banner', '-loglevel', 'error', '-y',
      '-f', 'lavfi', '-i', `color=c=0x203040:size=960x540:rate=24:duration=${DURATION}`,
      '-f', 'lavfi', '-i', `sine=frequency=320:duration=${DURATION}`,
      '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-preset', 'ultrafast',
      '-c:a', 'aac', '-shortest', MEDIA,
    ],
    { stdio: 'pipe' },
  );
}

function ensureSeed() {
  const seedPath = path.join(BASE, 'seed.json');
  fs.writeFileSync(
    seedPath,
    JSON.stringify(
      {
        mediaPath: MEDIA,
        cues: CUES,
        translations: { lang: 'zh-Hans', texts: TRANSLATIONS },
        devApi: true,
      },
      null,
      2,
    ),
    'utf8',
  );
  return seedPath;
}

function run(state, shotName) {
  const profile = path.join(BASE, `profile-${state}`);
  fs.rmSync(profile, { recursive: true, force: true });
  fs.mkdirSync(profile, { recursive: true });
  fs.mkdirSync(SHOTS, { recursive: true });
  const shot = path.join(SHOTS, shotName);
  fs.rmSync(shot, { force: true });

  const extra = (process.env.KIKUSUB_SHOT_ELECTRON_ARGS || '').split(/\s+/).filter(Boolean);
  const env = {
    ...process.env,
    KIKUSUB_ALLOW_MULTIPLE: '1',
    KIKUSUB_WIN_SIZE: '1360x838',
    KIKUSUB_SHOT_DELAY: '3200',
    KIKUSUB_OUTPUT_DIR: path.join(BASE, `out-${state}`),
    KIKUSUB_DATA_DIR: path.join(BASE, 'data'),
    KIKUSUB_PREFERENCES_PATH: path.join(BASE, 'prefs.json'),
    KIKUSUB_DEV_SEED: ensureSeed(),
    KIKUSUB_DEV_EVAL: evalFor(state),
  };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.NODE_OPTIONS;

  let stdout = '';
  try {
    stdout = execFileSync(
      'npx',
      ['electron', '.', `--user-data-dir=${profile}`, `--screenshot=${shot}`, ...extra],
      { cwd: path.join(ROOT, 'desktop'), env, stdio: 'pipe', timeout: 300_000 },
    ).toString();
  } catch (error) {
    stdout = `${error.stdout ?? ''}`;
    console.error(String(error.stderr ?? '').slice(-1600));
  }
  const evalError = stdout.split('\n').filter((row) => row.startsWith('[eval:error]')).pop();
  if (evalError) throw new Error(evalError);
  const line = stdout.split('\n').filter((row) => row.startsWith('[eval]')).pop();
  if (!line) throw new Error('渲染进程没有回传结果');
  return { result: JSON.parse(line.slice('[eval] '.length)), shot };
}

const failures = [];
function check(name, condition, detail) {
  if (condition) {
    console.log(`✅ ${name}`);
    return;
  }
  failures.push(name);
  console.error(`❌ ${name}${detail === undefined ? '' : `\n   ${JSON.stringify(detail)}`}`);
}

const shotsOnly = process.argv.includes('--shots-only');

ensureMedia();

const panel = run('panel', 'wave4-export-fonts-panel.png');
if (!panel.result.ok) {
  console.error(`❌ 页面脚本抛错：\n${panel.result.error}`);
  process.exit(1);
}
const monitor = run('monitor', 'wave4-monitor-bilingual.png');
if (!monitor.result.ok) {
  console.error(`❌ 页面脚本抛错：\n${monitor.result.error}`);
  process.exit(1);
}

const r = panel.result;
console.log('诊断：', JSON.stringify(r.diagnostics));
console.log(`📸 ${path.relative(ROOT, panel.shot)}`);
console.log(`📸 ${path.relative(ROOT, monitor.shot)}`);

if (!shotsOnly) {
  // ---- 分组与覆盖标签 ----
  check('字体下拉存在', r.fontsOk, r);
  check(
    '字体按「内置中日全覆盖 / 内置日式风格 / 本机已安装字体」分组',
    r.groups.includes('内置中日全覆盖') && r.groups.includes('内置日式风格（中文自动补全）'),
    r.groups,
  );
  check(
    '选项文案带覆盖标签（不只是名字）',
    r.fontOptions.some((label) => label.includes('日语风格 · 中文自动补全')),
    r.fontOptions,
  );
  check(
    '「日式放送」在列表里',
    r.fontOptions.some((label) => label.startsWith('日式放送')),
    r.fontOptions,
  );

  // ---- 缺字提示 ----
  check(
    '选中日式特化字体后给出「中文缺字自动补全」提示',
    r.note.includes('中文') && r.note.includes('补全'),
    r.note,
  );

  // ---- 监看 1:1：字体栈来自后端 ----
  check(
    '监看主行用后端下发的完整 css_stack（不是本地静态表）',
    typeof r.primaryStackVar === 'string' &&
      r.primaryStackVar.includes('BIZ UDGothic') &&
      r.primaryStackVar.includes('sans-serif'),
    r.primaryStackVar,
  );

  // ---- 双语副行独立字体 ----
  check('双语模式出现「原文字体」一栏', Boolean(r.secondaryOptions.length), r.rowLabels);
  check(
    '原文字体默认是「自动匹配」',
    r.secondaryOptions.some((label) => label.includes('自动匹配')),
    r.secondaryOptions,
  );
  check(
    'auto 配对是活的：换主字体（宋体）后副行跟着换成日文明朝',
    typeof r.autoProbe === 'string' && r.autoProbe.includes('Hiragino Mincho ProN'),
    r.autoProbe,
  );
  check(
    '手动指定副行字体后 CSS 变量真的变了',
    Boolean(r.pinned) && r.pinnedVar !== r.secondaryAutoVar && /"/.test(String(r.pinnedVar)),
    { pinned: r.pinned, pinnedVar: r.pinnedVar, auto: r.secondaryAutoVar },
  );
  check('样式面板没有报错（字体 key 全部被后端认得）', !r.styleWarn, r.styleWarn);

  // ---- 画面：双语叠字真的在渲染，且副行是另一款字体 ----
  const m = monitor.result;
  check(
    '监看画面渲染出双语两行（原文 + 译文）',
    m.diagnostics.captionLineCount === 2,
    m.diagnostics,
  );
  check(
    '主行用圆体',
    typeof m.primaryComputed === 'string' && m.primaryComputed.includes('Yuanti SC'),
    m.primaryComputed,
  );
  check(
    '副行用自动配对的日文黑体（与主行解耦）',
    typeof m.secondaryComputed === 'string' &&
      m.secondaryComputed.includes('Tsukushi B Round Gothic') &&
      m.secondaryComputed !== m.primaryComputed,
    { primary: m.primaryComputed, secondary: m.secondaryComputed },
  );

  for (const shot of [panel.shot, monitor.shot]) {
    check(`截图落盘：${path.basename(shot)}`, fs.existsSync(shot) && fs.statSync(shot).size > 0);
  }
}

if (failures.length) {
  console.error(`\n❌ Wave 4 字体 UI 回归失败 ${failures.length} 项`);
  process.exit(1);
}
console.log('\n✅ Wave 4 字体 UI 回归全部通过');
