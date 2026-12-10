/**
 * 翻译风格记忆库的前端状态与动作（2026-12-11）。
 *
 * 三块闭环都收在这一层，组件只负责渲染：
 *
 * 1. **零摩擦采集**：核对台一句「记入风格校准」（`captureCurrentCue` 读 `ai_initial`
 *    与当前译文对比）、全片收割抽屉（`harvest`）；入库后立刻刷新内存与统计；
 * 2. **管理页**：三元组 / 分组 / 词偏好的增删改与预览；
 * 3. **复利蒸馏**：把当前分组的三元组打包成外部模型可读的元提示词（`distill`）。
 *
 * 为什么不写进 `store.svelte.ts`：那个文件有行数预算（红线 11），而这里只服务
 * 风格库页面与核对台的两颗按钮。`ai_initial` 从 `app.translations[lang]` 读——
 * 它是会话快照的一部分，不需要额外请求。
 */

import { api, type StyleCandidate, type StyleExample, type StyleProfile, type StyleStats, type StyleTermPref } from './api';
import { app, play, toast, translationAt } from './store.svelte';

export interface StyleDraft {
  id: string;
  jp: string;
  bad_zh: string;
  good_zh: string;
  reason: string;
  terms: string;
  pinned: boolean;
  source: string;
  profile: string;
}

const EMPTY_STATS: StyleStats = {
  examples: 0,
  pinned: 0,
  term_prefs: 0,
  profiles: 1,
  films: 0,
  avg_pass_rate: 0,
  recent_pass_rates: [],
};

function emptyDraft(profile = 'default'): StyleDraft {
  return {
    id: '',
    jp: '',
    bad_zh: '',
    good_zh: '',
    reason: '',
    terms: '',
    pinned: false,
    source: '',
    profile,
  };
}

interface StyleState {
  loaded: boolean;
  loading: boolean;
  saving: boolean;
  profiles: StyleProfile[];
  examples: StyleExample[];
  term_prefs: StyleTermPref[];
  active: string;
  stats: StyleStats;
  /** 顶部三列快速录入。 */
  quick: StyleDraft;
  /** 单句「记入风格校准」确认条。 */
  captureOpen: boolean;
  capture: StyleDraft;
  /** 全片收割抽屉。 */
  harvestOpen: boolean;
  harvestLoading: boolean;
  harvestCandidates: StyleCandidate[];
  harvestPass: { total: number; with_ai: number; accepted: number; edited: number; pass_rate: number };
  harvestSelected: number[];
  harvestProfile: string;
  harvestMediaName: string;
  /** 批次预览（自动 API / 复制提示词之前）。 */
  previewOpen: boolean;
  previewBusy: boolean;
  previewCount: number;
  previewPinned: number;
  previewDynamic: number;
  previewTermPrefs: number;
  previewChars: number;
  previewItems: { id: string; jp: string; pinned: boolean }[];
  /** 蒸馏弹窗。 */
  distillOpen: boolean;
  distillBusy: boolean;
  distillPrompt: string;
  distillCount: number;
  /** 批量导入弹窗。 */
  importOpen: boolean;
  importText: string;
  importing: boolean;
  exporting: boolean;
}

export const styleMemory = $state<StyleState>({
  loaded: false,
  loading: false,
  saving: false,
  profiles: [{ id: 'default', name: '通用默认', description: '', max_inject: 12, max_pinned: 5 }],
  examples: [],
  term_prefs: [],
  active: 'default',
  stats: { ...EMPTY_STATS },
  quick: emptyDraft(),
  captureOpen: false,
  capture: emptyDraft(),
  harvestOpen: false,
  harvestLoading: false,
  harvestCandidates: [],
  harvestPass: { total: 0, with_ai: 0, accepted: 0, edited: 0, pass_rate: 0 },
  harvestSelected: [],
  harvestProfile: 'default',
  harvestMediaName: '', 
  previewOpen: false,
  previewBusy: false,
  previewCount: 0,
  previewPinned: 0,
  previewDynamic: 0,
  previewTermPrefs: 0,
  previewChars: 0,
  previewItems: [],
  distillOpen: false,
  distillBusy: false,
  distillPrompt: '',
  distillCount: 0,
  importOpen: false,
  importText: '',
  importing: false,
  exporting: false,
});

/** 当前分组下的样例（`default` 分组同时收编未分组的老数据）。 */
export function activeExamples(): StyleExample[] {
  return styleMemory.examples.filter(
    (row) => row.profile === styleMemory.active || row.profile === 'default',
  );
}

export function activeTermPrefs(): StyleTermPref[] {
  return styleMemory.term_prefs.filter(
    (row) => row.profile === styleMemory.active || row.profile === 'default',
  );
}

export function activeProfileName(): string {
  return styleMemory.profiles.find((row) => row.id === styleMemory.active)?.name ?? '通用默认';
}

function applyPayload(data: {
  profiles?: StyleProfile[];
  examples?: StyleExample[];
  term_prefs?: StyleTermPref[];
  active_profile?: string;
  stats?: StyleStats;
}) {
  if (data.profiles) styleMemory.profiles = data.profiles;
  if (data.examples) styleMemory.examples = data.examples;
  if (data.term_prefs) styleMemory.term_prefs = data.term_prefs;
  if (data.active_profile) styleMemory.active = data.active_profile;
  if (data.stats) styleMemory.stats = data.stats;
}

export async function loadStyleMemory(force = false): Promise<void> {
  if (styleMemory.loaded && !force) return;
  styleMemory.loading = true;
  try {
    const data = await api.styleMemory();
    styleMemory.profiles = data.profiles;
    styleMemory.examples = data.examples;
    styleMemory.term_prefs = data.term_prefs;
    styleMemory.active = data.active_profile || 'default';
    styleMemory.stats = data.stats;
    styleMemory.loaded = true;
  } catch (err) {
    toast((err as Error).message, 'error');
  } finally {
    styleMemory.loading = false;
  }
}

export function setActiveStyleProfile(id: string): void {
  if (!id) return;
  styleMemory.active = id;
}

function toCard(draft: StyleDraft): Partial<StyleExample> {
  const terms = String(draft.terms || '')
    .split(/[,，、\s]+/)
    .map((item) => item.trim())
    .filter(Boolean);
  const card: Partial<StyleExample> = {
    jp: draft.jp.trim(),
    bad_zh: draft.bad_zh.trim(),
    good_zh: draft.good_zh.trim(),
    reason: draft.reason.trim(),
    terms,
    pinned: draft.pinned,
    source: draft.source.trim(),
    profile: draft.profile || styleMemory.active,
  };
  if (draft.id) card.id = draft.id;
  return card;
}

/** 入库一条（同内容 / 同 id 走 upsert，不会变成两条）。 */
export async function saveStyleEntry(draft: StyleDraft): Promise<StyleExample | null> {
  if (!draft.jp.trim() || !draft.good_zh.trim()) {
    toast('原文与「我的理想译文」都不能空着', 'warn');
    return null;
  }
  styleMemory.saving = true;
  try {
    const data = await api.saveStyleExample(toCard(draft));
    if (data.stats) styleMemory.stats = data.stats;
    if (data.example) {
      const at = styleMemory.examples.findIndex((row) => row.id === data.example!.id);
      if (at >= 0) styleMemory.examples[at] = data.example;
      else styleMemory.examples = [data.example, ...styleMemory.examples];
    }
    return data.example;
  } catch (err) {
    toast((err as Error).message, 'error');
    return null;
  } finally {
    styleMemory.saving = false;
  }
}

/* ---------------------------------------------------------------- 顶部快速录入 */

export async function submitStyleQuick(): Promise<boolean> {
  const saved = await saveStyleEntry(styleMemory.quick);
  if (!saved) return false;
  styleMemory.quick = emptyDraft(styleMemory.active);
  toast('已收录 1 条对比样本');
  return true;
}

export async function deleteStyleEntry(id: string): Promise<void> {
  try {
    const data = await api.deleteStyleExample(id);
    styleMemory.examples = styleMemory.examples.filter((row) => row.id !== id);
    if (data.stats) styleMemory.stats = data.stats;
    toast('已删除 1 条样本');
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

export async function toggleStylePinned(example: StyleExample): Promise<void> {
  try {
    const data = await api.pinStyleExample(example.id, !example.pinned);
    example.pinned = !example.pinned;
    if (data.stats) styleMemory.stats = data.stats;
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

/* ---------------------------------------------------------------- 分组 / 词偏好 */

export async function createStyleProfile(name: string): Promise<boolean> {
  const value = String(name || '').trim();
  if (!value) return false;
  try {
    const data = await api.saveStyleProfile({ name: value });
    styleMemory.profiles = data.profiles;
    styleMemory.stats = data.stats;
    const created = data.profiles[data.profiles.length - 1];
    if (created) styleMemory.active = created.id;
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

export async function removeStyleProfile(id: string): Promise<void> {
  try {
    const data = await api.deleteStyleProfile(id);
    styleMemory.profiles = data.profiles;
    styleMemory.examples = styleMemory.examples.map((row) =>
      row.profile === id ? { ...row, profile: 'default' } : row,
    );
    styleMemory.term_prefs = styleMemory.term_prefs.map((row) =>
      row.profile === id ? { ...row, profile: 'default' } : row,
    );
    if (styleMemory.active === id) styleMemory.active = 'default';
    styleMemory.stats = data.stats;
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

/** 词偏好：`jp → prefer（不用：avoid…）`。 */
export async function saveStyleTermPref(input: {
  id?: string;
  jp: string;
  prefer: string;
  avoid?: string;
}): Promise<boolean> {
  if (!input.jp.trim() || !input.prefer.trim()) {
    toast('词与偏好译法都不能空着', 'warn');
    return false;
  }
  try {
    const data = await api.saveStyleTermPref({
      id: input.id,
      jp: input.jp.trim(),
      prefer: input.prefer.trim(),
      avoid: (input.avoid || '')
        .split(/[,，、/]+/)
        .map((item) => item.trim())
        .filter(Boolean),
      profile: styleMemory.active,
    });
    styleMemory.term_prefs = data.term_prefs;
    styleMemory.stats = data.stats;
    return true;
  } catch (err) {
    toast((err as Error).message, 'error');
    return false;
  }
}

export async function removeStyleTermPref(id: string): Promise<void> {
  try {
    const data = await api.deleteStyleTermPref(id);
    styleMemory.term_prefs = data.term_prefs;
    styleMemory.stats = data.stats;
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

/* ---------------------------------------------------------------- 单句采集 */

/** 某条当前译文对应的 AI 初译（没有轨 / 旧轨时为空串）。 */
export function aiInitialAt(index: number): string {
  const track = app.translations?.[app.trackLang];
  if (!track) return '';
  const list = track.ai_initial || [];
  return String(list[index] ?? '');
}

/** 这一句是否值得「记入风格校准」：有 AI 初译且与当前译文不同。 */
export function hasStyleDiff(index: number): boolean {
  const ai = aiInitialAt(index).trim();
  if (!ai) return false;
  return ai !== String(translationAt(index) || '').trim();
}

/** 核对台单句按钮：打开预填好的确认条。 */
export function openStyleCapture(index = play.selected): void {
  const cue = app.cues[index];
  if (!cue) {
    toast('当前没有选中句', 'warn');
    return;
  }
  styleMemory.capture = {
    ...emptyDraft(styleMemory.active),
    jp: String(cue.text || '').slice(0, 240),
    bad_zh: aiInitialAt(index).slice(0, 240),
    good_zh: String(translationAt(index) || '').slice(0, 240),
    source: `${app.media?.name ?? ''} ${cueIndexLabel(index)}`.trim(),
  };
  styleMemory.captureOpen = true;
}

function cueIndexLabel(index: number): string {
  const cue = app.cues[index];
  if (!cue) return '';
  const total = Math.max(0, cue.start);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = Math.floor(total % 60);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${pad(h)}:${pad(m)}:${pad(s)}`;
}

export async function saveStyleCapture(): Promise<boolean> {
  const saved = await saveStyleEntry(styleMemory.capture);
  if (!saved) return false;
  styleMemory.captureOpen = false;
  toast('已记入风格校准库');
  return true;
}

/* ---------------------------------------------------------------- 全片收割 */

export async function openStyleHarvest(): Promise<void> {
  styleMemory.harvestOpen = true;
  styleMemory.harvestLoading = true;
  styleMemory.harvestProfile = styleMemory.active;
  try {
    const data = await api.styleCandidates(app.trackLang);
    styleMemory.harvestCandidates = data.candidates;
    styleMemory.harvestPass = {
      total: data.total,
      with_ai: data.with_ai,
      accepted: data.accepted,
      edited: data.edited,
      pass_rate: data.pass_rate,
    };
    styleMemory.harvestSelected = data.candidates.slice(0, 15).map((row) => row.index);
    styleMemory.harvestMediaName = data.media_name || '';
  } catch (err) {
    toast((err as Error).message, 'error');
    styleMemory.harvestCandidates = [];
  } finally {
    styleMemory.harvestLoading = false;
  }
}

export function closeStyleHarvest(): void {
  styleMemory.harvestOpen = false;
}

export function toggleHarvestIndex(index: number): void {
  styleMemory.harvestSelected = styleMemory.harvestSelected.includes(index)
    ? styleMemory.harvestSelected.filter((item) => item !== index)
    : [...styleMemory.harvestSelected, index];
}

/** 批量入库选中句 + 记本片通过率（一次操作，失败逐条提示）。 */
export async function saveStyleHarvest(): Promise<number> {
  const chosen = styleMemory.harvestCandidates.filter((row) =>
    styleMemory.harvestSelected.includes(row.index),
  );
  if (!chosen.length) {
    toast('先勾选要收录的句子', 'warn');
    return 0;
  }
  let saved = 0;
  for (const row of chosen) {
    const example = await saveStyleEntry({
      ...emptyDraft(styleMemory.harvestProfile),
      jp: row.jp,
      bad_zh: row.bad_zh,
      good_zh: row.good_zh,
      source: (styleMemory.harvestPass as never as { media_name?: string }).media_name || '',
    });
    if (example) saved += 1;
  }
  try {
    await api.styleFilmMetrics({
      profile: styleMemory.harvestProfile,
      total_cues: styleMemory.harvestPass.with_ai,
      ai_accepted_as_is: styleMemory.harvestPass.accepted,
    });
  } catch {
    /* 通过率是附加指标：写失败不拦住已入库的样本 */
  }
  await loadStyleMemory(true);
  styleMemory.harvestOpen = false;
  toast(`已沉淀 ${saved} 条对比样本 · 本片初译通过率 ${Math.round(styleMemory.harvestPass.pass_rate * 100)}%`);
  return saved;
}

/* ---------------------------------------------------------------- 批次预览 / 蒸馏 / 导入导出 */

/** 预览「这一批会带哪几条」（不推进 used_count）。 */
export async function previewStyleBatch(from = 1, to = 0): Promise<void> {
  styleMemory.previewBusy = true;
  try {
    const data = await api.stylePreviewMatch({
      profile: styleMemory.active,
      from_index: from,
      to_index: to || app.cues.length,
    });
    styleMemory.previewCount = data.preview.count;
    styleMemory.previewPinned = data.preview.pinned;
    styleMemory.previewDynamic = data.preview.dynamic;
    styleMemory.previewTermPrefs = data.preview.term_prefs;
    styleMemory.previewChars = data.preview.chars;
    styleMemory.previewItems = data.preview.items;
    styleMemory.previewOpen = true;
  } catch (err) {
    toast((err as Error).message, 'error');
  } finally {
    styleMemory.previewBusy = false;
  }
}

export async function openStyleDistill(basePrompt = ''): Promise<void> {
  styleMemory.distillOpen = true;
  styleMemory.distillBusy = true;
  try {
    const data = await api.styleDistillPrompt({
      profile: styleMemory.active,
      base_prompt: basePrompt,
    });
    styleMemory.distillPrompt = data.prompt;
    styleMemory.distillCount = data.count;
  } catch (err) {
    toast((err as Error).message, 'error');
    styleMemory.distillPrompt = '';
  } finally {
    styleMemory.distillBusy = false;
  }
}

export async function copyStyleDistill(): Promise<void> {
  const text = styleMemory.distillPrompt.trim();
  if (!text) return;
  try {
    if (window.kikusub?.writeClipboard) await window.kikusub.writeClipboard(text);
    else await navigator.clipboard.writeText(text);
    toast('已复制蒸馏提示词 · 粘给外部模型即可');
  } catch (err) {
    toast((err as Error).message, 'error');
  }
}

export function openStyleImport(): void {
  styleMemory.importOpen = true;
}

export function closeStyleImport(): void {
  styleMemory.importOpen = false;
}

export async function importStyleTriplets(): Promise<void> {
  const body = styleMemory.importText.trim();
  if (!body) {
    toast('先粘贴要导入的内容', 'warn');
    return;
  }
  styleMemory.importing = true;
  try {
    const data = await api.importStyleTriplets({ text: body, profile: styleMemory.active });
    await loadStyleMemory(true);
    styleMemory.importText = '';
    styleMemory.importOpen = false;
    toast(`已并入 ${data.imported} 条 · 跳过 ${data.skipped} 条`);
  } catch (err) {
    toast(`导入失败：${(err as Error).message}`, 'error');
  } finally {
    styleMemory.importing = false;
  }
}

let lastExportDir = '';

export async function exportStyleMemory(format: 'json' | 'tsv' | 'md'): Promise<void> {
  if (styleMemory.exporting) return;
  const bridge = typeof window !== 'undefined' ? window.kikusub : undefined;
  if (!bridge?.pickSavePath) {
    toast('当前环境不支持原生保存对话框（请用桌面版导出）', 'error');
    return;
  }
  const label = format === 'tsv' ? 'TSV 表格' : format === 'md' ? 'Markdown 表格' : 'JSON 备份';
  const suggested = lastExportDir
    ? `${lastExportDir}/translation-style.${format}`
    : `translation-style.${format}`;
  const picked = await bridge.pickSavePath(suggested, [{ name: label, extensions: [format] }], '导出翻译风格库');
  if (!picked) return;
  styleMemory.exporting = true;
  try {
    const data = await api.exportStyleMemory({ format, out: picked });
    const path = data.path || picked;
    const cut = Math.max(path.lastIndexOf('/'), path.lastIndexOf('\\'));
    if (cut > 0) lastExportDir = path.slice(0, cut);
    toast(`已导出 ${data.count} 条风格样本（${path}）`, 'info', {
      label: '在访达中显示',
      run: () => void window.kikusub?.revealInFinder?.(path),
    });
  } catch (err) {
    toast(`导出失败：${(err as Error).message}`, 'error');
  } finally {
    styleMemory.exporting = false;
  }
}


/* ---------------------------------------------------------------- 翻译页的分组选择 */

const PROFILE_KEY = 'kikusub.styleProfile';

/** 上次选择的风格分组（空串 = 关闭）。翻译页与复制提示词共用这一份。 */
export const styleProfileChoice = $state({
  value: (() => {
    try {
      return localStorage.getItem(PROFILE_KEY) || '';
    } catch {
      return '';
    }
  })(),
});

export function setStyleProfileChoice(id: string): void {
  styleProfileChoice.value = id;
  try {
    localStorage.setItem(PROFILE_KEY, id);
  } catch {
    /* 隐私模式写不进去：这次会话仍然生效 */
  }
}

/** 当前翻译输出要用的分组（空串 = 关闭）。 */
export function currentStyleProfile(): string {
  return styleProfileChoice.value;
}
