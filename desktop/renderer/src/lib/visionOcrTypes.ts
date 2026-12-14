/**
 * 画面文字（On-Screen Text）提取的类型定义。
 *
 * 从 `api.ts` 搬出来的原因只有一条：`api.ts` 顶在行数预算上（红线 11，
 * `tests/test_big_file_budget.py`），而这两个接口只被画面文字链路用到。
 *
 * 2026-12-14 新增三处与服务端对齐的字段：
 * - `replaced_empty_cues`：这次识别把几条**空占位字幕块**原地替换掉了
 *   （用户先拉空块盖住整段再点「画面文字」是设计内用法）；
 * - `truncated_by_budget`：候选文字卡多于本次 VLM 调用上限，后半段没精校；
 * - `vlm_verified`：`false` 表示本机多模态模型没参与，文本来自 Apple Vision
 *   多帧共识（能出条，但汉字精度未经高清精校）。
 */

export interface LocalVisionOcrSegment {
  start: number;
  end: number;
  start_tc: string;
  end_tc: string;
  range_tc: string;
  text_kind: 'title_card' | 'notice' | 'hardsub' | 'sign' | 'none';
  language: string;
  char_count: number;
  line_count: number;
  confidence: number;
  applied?: boolean;
  cue_index?: number | null;
  /** 敏感模式下服务端会物理剔除这两个字段（零正文外泄）。 */
  text?: string;
  lines?: string[];
}

export interface LocalVisionOcrResponse {
  start: number;
  end: number;
  start_tc: string;
  end_tc: string;
  range_tc: string;
  /** `static_plateau` / `vision_timeline` / `dynamic_grid`。 */
  mode: string;
  /** Apple Vision 切出的文字卡段数（`vision_timeline` 模式下有意义）。 */
  vision_runs?: number;
  thumbnails_sampled: number;
  candidates_detected: number;
  candidates_checked: number;
  vlm_calls: number;
  truncated_by_budget?: boolean;
  vlm_verified?: boolean;
  skipped_collisions: number;
  replaced_empty_cues?: number;
  found: number;
  inserted: number;
  applied: boolean;
  handoff_resolved: number;
  handoff_resolved_ids: string[];
  segments: LocalVisionOcrSegment[];
  sensitive: boolean;
  redacted: boolean;
  model: string;
  trace_html: string;
  elapsed_ms: number;
  cue_count: number;
}
