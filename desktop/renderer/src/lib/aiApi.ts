/**
 * AI 配置 / 单句判定 / 提案 / 结构建议 / 断句重排 API（2026-12-14 从 api.ts 抽出，红线 11）。
 *
 * `req` 由 `api.ts` 注入，保持零运行时依赖；类型通过 `import type` 从 `./api` 取，
 * 运行期不反向依赖 `api.ts`（避免环）。
 */
import type {
  AiConfig, AiProposal, AiProposalPayload, AiArbitrationRequest, AiArbitrationResult,
  AiTranslateCueResult, Cue, StructurePayload, StructureApplyPayload,
  ReshapePromptPayload, ReshapeDraft, ReshapeApplyPayload, LocalModelStatus, LocalModelLoadResult,
  JobSnapshot, ApplyStructureRequest,
} from './api';

export type AiReq = <T>(path: string, init?: RequestInit) => Promise<T>;

export function aiApi(req: AiReq) {
  return {
getAiConfig: () => req<AiConfig>('/api/ai/config'),

patchAiConfig: (patch: Partial<{
  enabled: boolean;
  base_url: string;
  model: string;
  chunk_cues: number;
  translate_chunk_cues: number;
  context_cues: number;
  arbitrate_base_url: string;
  arbitrate_model: string;
  local_context: number;
  auto_arbitrate: boolean;
}>) => req<AiConfig>('/api/ai/config', { method: 'PATCH', body: JSON.stringify(patch) }),

localModelStatus: () => req<LocalModelStatus>('/api/ai/local-model/status'),

loadLocalModel: (context: number) =>
  req<LocalModelLoadResult>('/api/ai/local-model/load', {
    method: 'POST',
    body: JSON.stringify({ context }),
  }),

arbitrateAi: (
  payload: AiArbitrationRequest,
  opts: {
    globalKey: string;
    arbitrateKey?: string;
    useArbitrate: boolean;
    signal?: AbortSignal;
  },
) =>
  req<AiArbitrationResult>('/api/ai/arbitrate', {
    method: 'POST',
    body: JSON.stringify(payload),
    headers: {
      'X-AI-Key': opts.globalKey,
      ...(opts.useArbitrate ? { 'X-AI-Arbitrate-Key': opts.arbitrateKey || '' } : {}),
    },
    signal: opts.signal,
  }),

/** 让单句判定模型把第 index 条原文翻成 lang；不写轨、不进历史。 */
translateCue: (
  payload: { index: number; lang?: string },
  opts: { globalKey: string; arbitrateKey?: string; useArbitrate: boolean; signal?: AbortSignal },
) =>
  req<AiTranslateCueResult>('/api/ai/translate-cue', {
    method: 'POST',
    body: JSON.stringify(payload),
    headers: {
      'X-AI-Key': opts.globalKey,
      ...(opts.useArbitrate ? { 'X-AI-Arbitrate-Key': opts.arbitrateKey || '' } : {}),
    },
    signal: opts.signal,
  }),

testAi: (payload: { base_url: string; model: string }, key: string) =>
  req<{ ok: boolean; latency_ms: number; model: string; host: string }>('/api/ai/test', {
    method: 'POST',
    body: JSON.stringify(payload),
    // 只在这一跳带上 key；它不落盘、不进日志
    headers: { 'X-AI-Key': key },
  }),

listAiModels: (payload: { base_url: string; model?: string }, key: string) =>
  req<{ models: string[]; host: string }>('/api/ai/models', {
    method: 'POST',
    body: JSON.stringify(payload),
    headers: { 'X-AI-Key': key },
  }),

createAiJob: (
  payload: {
    kind?: 'polish' | 'translate';
    base_url: string;
    model: string;
    chunk_cues: number;
    context_cues: number;
    lang: string;
    dst_lang?: string;
    mode?: 'single' | 'dual';
    /** 处理范围（1 基、含两端）：只生成这一段的提案。 */
    from_index?: number;
    to_index?: number;
    /** 补译范围：仅翻译指定全片 1 基条号。 */
    indices?: number[];
    /** 翻译风格校准分组（只对 translate 生效；空串 = 关闭）。 */
    style_profile?: string;
  },
  key: string,
) =>
  req<JobSnapshot>('/api/ai/jobs', {
    method: 'POST',
    body: JSON.stringify(payload),
    headers: { 'X-AI-Key': key },
  }),

// ---- AI 提案（M1：读取 / 另存 / 应用）------------------------------------
getAiProposal: (kind: 'polish' | 'translate' = 'polish', lang = '') => {
  const q = new URLSearchParams({ kind });
  if (lang) q.set('lang', lang);
  return req<AiProposalPayload>(`/api/ai/proposal?${q}`);
},

saveAiProposal: (proposal: AiProposal, kind: 'polish' | 'translate' = 'polish', lang = '') =>
  req<{ path: string; count: number; warnings: string[] }>('/api/ai/proposal', {
    method: 'POST',
    body: JSON.stringify({ kind, lang, proposal }),
  }),

importAiProposal: (path: string, kind: 'polish' | 'translate' = 'polish', lang = '') =>
  req<{ path: string; from: string; count: number; warnings: string[] }>('/api/ai/proposal/import', {
    method: 'POST',
    body: JSON.stringify({ path, kind, lang }),
  }),

applyAiProposal: (payload: {
  kind?: 'polish' | 'translate';
  lang?: string;
  accept?: number[] | null;
  edits?: Record<number, string>;
  proposal?: AiProposal;
}) =>
  req<{
    cues: Cue[];
    count: number;
    can_undo: boolean;
    can_redo: boolean;
    changed: number;
    warnings: string[];
  }>('/api/ai/apply', { method: 'POST', body: JSON.stringify(payload) }),


// ---- 结构建议（Phase 1：合并 / 改时间 / 改文字 / 新增 / 删除）------------
getStructure: () => req<StructurePayload>('/api/ai/structure'),

parseStructure: (text: string) =>
  req<StructurePayload>('/api/ai/structure/from-json', {
    method: 'POST',
    body: JSON.stringify({ text }),
  }),

applyStructure: (payload: ApplyStructureRequest) =>
  req<StructureApplyPayload>('/api/ai/structure/apply', {
    method: 'POST',
    body: JSON.stringify(payload),
  }),

deleteStructure: () =>
  req<{ removed: boolean; path: string }>('/api/ai/structure', { method: 'DELETE' }),

getStructurePrompt: (mode: 'single' | 'dual' = 'single') =>
  req<{ prompt: string; count: number; chars: number; mode: string; alt_count: number }>(
    `/api/ai/structure/prompt?mode=${mode}`,
  ),

// ---- 断句重排（整份换稿：条数与时间码都可变）----------------------------
getReshapePrompt: (
  mode: 'single' | 'dual',
  from = 1,
  to: number | null = null,
  templateId = '',
  background = '',
) => {
  const query = new URLSearchParams({
    mode,
    from_index: String(from),
  });
  if (to !== null) query.set('to_index', String(to));
  if (templateId) query.set('template_id', templateId);
  if (background.trim()) query.set('background', background.trim());
  return req<ReshapePromptPayload>(`/api/ai/reshape/prompt?${query.toString()}`);
},

parseReshape: (text: string, from: number, to: number | null, flattenNewlines = true) =>
  req<ReshapeDraft & { flattened_newlines?: number }>('/api/ai/reshape/from-text', {
    method: 'POST',
    body: JSON.stringify({
      text,
      from_index: from,
      to_index: to,
      flatten_newlines: flattenNewlines,
    }),
  }),

applyReshape: (payload: {
  cues: Cue[];
  from_index: number;
  to_index: number | null;
  digest: string;
  label?: string;
}) =>
  req<ReshapeApplyPayload>('/api/ai/reshape/apply', {
    method: 'POST',
    body: JSON.stringify(payload),
  }),

/** 四类提案文件的存在性/版本（2 秒轮询用；只 stat，不拉正文）。 */
proposalStatus: () =>
  req<{
    media_stem: string;
    revision: string;
    items: {
      kind: 'polish' | 'translate' | 'structure' | 'reshape';
      lang: string;
      path: string;
      name: string;
      mtime: number;
      mtime_ns: number;
      size: number;
    }[];
  }>('/api/proposals/status'),

/** 外部 agent 落盘的断句重排提案（只读预览；应用仍走 /apply）。 */
getReshapeProposal: () =>
  req<{
    path: string;
    stale: boolean;
    source: Record<string, any>;
    cues: Cue[];
    text: string;
    diagnostics: Record<string, any>;
    notes: string[];
    range: { from: number; to: number; total: number };
  }>('/api/ai/reshape/proposal'),
  };
}
