# 进行中的专项（跨会话必须能接上）

> 从 `AGENTS.md` 拆出（2026-11-16）。这里只记**「做到哪、下一步是什么」**；方向与红线在
> [AGENTS.md](../../AGENTS.md)，待办清单在 [backlog.md](../backlog.md)，参数默认值以
> [params-and-presets.md](params-and-presets.md) 与源码为准。
>
> **维护口径（2026-12-11 阶段 e 收紧）**：专项一旦**收官**，只留「结论 + 一个入口」——
> 结论是那条不再讨论的判断（默认值 / 后端 / 止损线），入口是细节文档或参数名。实测数字、
> 过程叙事、被推翻的中间方案一律不再留在这里（它们在细节文档或 git 历史里）。
> 一个专项三个月没人动，就该从本节移到细节文档。

## P0 时机修复 + 拟声质检（已落地）

- **句首静音拉回**：`core/timing_repair.py`，`whisper.enable_start_repair` 默认开。四道闸门：
  `head_removed` / 纯拟声 / 「…」+单双假名 / 单双假名保底。CTC 对齐路径不做（对齐层自己给逐字时间）。
  **结论**：当前 VAD 分段本身已经够紧，拉回在现网片源上命中率很低——它治的是「段首混进前一句尾音」，
  不是「句首缺字」（那是 `qwen.vad_onset_pad_ms`，见日线 P0-1）。历史明细见 git。
- **纯拟声进队列而不是静默删除**：`nonverbal` kind（最多 20 条）。`whisper.nonverbal_qa` 默认开，
  `qwen.nonverbal_qa` 默认关——Qwen 对呼吸声敏感，长片一次能多出二十条待核；参数保留，需要时手动开。
  **只改队列可见性，不动字幕文本与 CER。**

## P1 VAD 后端 A/B（已收口）

**结论（不再讨论）**：

- `core/vad.py` 只留两个经过验证的后端：`silero`（20s 窗，无额外权重）与 `whisperseg`（**默认**）。
  TEN 的适配在 `tools/eval/ten_backend.py`，不进内核。Qwen 固定 Silero（同一后端在 Qwen 上 CER 更差），
  参数只对 Whisper 开放。
- **默认切分器 = WhisperSeg**；Silero 20s 留作兼容选项。
- 「漏块」多数是 `score_srt.py` 把跨边界整条字幕算进来造成的**切分点误报**，不是 ASR 漏识别；
  超长条的真因是 `merge_fragmented_cues` 的容差，不是 VAD 段过长——把容差收回 `max_cue_dur` 即可，
  压短送模段反而更贵更差。
- 权重走 `core/model_fetch.py`（直连失败才走镜像）落到 `models/whisperseg/`；设置页
  「引擎与模型 → 切分器权重」可看就绪状态并预下载。
- 同轮落地的 **P2 双引擎顺序协同**：主引擎写主稿、副引擎只读进第二列；两侧用不同 VAD；中间强制
  `release()` + `mps.empty_cache()` 并过可用内存闸门；副稿经去重 / 置信度筛选后以 `ensemble` 进质检。

细节与全部实测数字：[P1-VAD后端AB实验方案](../P1-VAD后端AB实验方案-2026-11-20.md) §7、
[P2 设计](../P2-双引擎顺序协同设计-2026-11-20.md)。

## P3 人声分离「仅用于 VAD」（收官）

- 默认档 `vad_only`：Demucs 只喂 VAD，**ASR 仍读原声**；高级档 `to_asr` 保留「分离人声送识别」。
- **结论**：`to_asr` 在纯歌声段更强，但在对白段会退化（分离削清辅音，实测被证实），所以
  **默认只服务 VAD**。两组 plain / vad_only 的 ASR 16k wav sha256 相同——收益只来自 VAD 边界。
- 参数面板：VAD 阈值旁显示当前切分器的标定推荐（WhisperSeg / Silero 各一档），一击「用推荐值」；
  「句首提前」标记为仅 Silero 生效并置灰（代码也按实际后端门控，不会出现 UI 与行为不一致）。
- 细节与对照数字：[P3-人声分离仅VAD-2026-11-20.md](../P3-人声分离仅VAD-2026-11-20.md)，
  复跑脚本 `tools/eval/sep_ab.py`。

### P3 后续：人声绝对能量门控（已落地）

- **问题**：`vad_only` 下 Demucs 的 vocals 在纯音乐 / 环境段不是绝对零，VAD 会把 −76～−85 dBFS 的串音
  判成语音，`dynaudnorm` 再把底噪抬起来，ASR 于是产出幻觉字幕。
- **不能改成 VAD 直接听 raw**：实测同一段歌曲 `vad_only` CER 明显变差（插入也涨），违反红线 4。
  最终**保留 dynaudnorm 做检测**，另解一份未归一化的 vocals 电平，**只给门控用**。
- **实现**：`core/vad.py` 的 `VOCAL_GATE_DBFS` 与 `gate_stamps_by_energy()`；三条引擎在 VAD 之后、
  clamp / merge 之前门控；`load_wav_mono(peak_gain_out=…)` 用于还原峰值归一化增益（否则 −85 dBFS
  的段会被放大 85 倍后看起来是 −50，门控失效）。
- **标定**：阈值取「幻觉段与真实对白中位之间」，再往保守一侧留——降到 −60 会误删轻声句。数值在源码常量。
- **结论**：能量门控**只治近静音幻觉**，不解决确实有人声能量的喘息 / 拟声条目（那是 §3.4.3 的
  `nonverbal` 队列）。A/B 上 CER / 漏块 / 插入与基线逐项一致，送模 wav 的 sha256 相同。

## 转写页布局与任务编排（均已收官）

- **布局**：左栏拆成「基础设置与范围 / 结果与协同模式 / 已有字幕」三张轻卡片，提示独占一行；
  右栏「VAD 切分器」下拉按容器宽度退回单列。
- **任务编排**：`产出 × 范围 × 引擎` 三个轴（主稿 / 第二版 / 两版一起）；第二版支持区间
  （`apply=replace_range + alt_review` 只替换该区间内的 B，核对台一条不动）；范围跨切页保留；
  底栏任务条常驻主按钮 + 右栏「现在的稿」。决策纯逻辑在 `lib/transcribePlan.ts`
  （`desktop/test/transcribePlan.test.mjs`），服务端回归在 `tests/test_server_alt_review.py`。
- 契约正文：§3.4.2「转写页：范围、档位与产出」（`review-console.md`）。

## 转录引擎标定（四引擎均已完成一轮）

- Anime Whisper：[转录标定-AnimeWhisper-2026-11.md](../archive/转录标定-AnimeWhisper-2026-11.md)
  （分窗 VAD、默认参数、句首尾发声剔除）。
- Qwen3-ASR + CTC：[转录标定-Qwen-2026-11.md](../archive/转录标定-Qwen-2026-11.md)
  （分窗 VAD 是最大收益；内存建议已修正）。
- 中文两个引擎：[转录标定-中文-2026-11.md](../archive/转录标定-中文-2026-11.md)
  （四处修复；脚本在 `tune/zh`）。

### 中文强制对齐与 ITN 落地

四层一起落地，**默认参数已固化进引擎绑定预设**（见 [params-and-presets.md](params-and-presets.md)）：

1. **通用强制对齐**：`core/forced_aligner.py` 接入 Qwen3-ForcedAligner（`transformers` 原生
   `Qwen3ASRForTokenClassification`，MPS 加速），标点与空格零时长附着以保留停顿空隙；设置页
   「辅助权重（切分器 / 强制对齐）」暴露状态与下载入口。
2. **无对齐器兜底**：`core/text_cues_zh.py` 按音节 / 字符权重分配（标点空格 0、英文词按长度），
   降级路径接 `core/timing_repair.py` 的段首静音拉回。
3. **ITN**：纯 Python `core/itn_zh.py`（百分比 / 时刻 / 日期 / 单位）。
4. **提速与 AI 校对**：FireRed 默认多线程 + 批解码，新增短视频去句末标点开关；
   `core/ai_polish.py` 新增中文 / 词表专用系统提示词。

**通用对齐层**（`core/align_layer.py`）另给任意日语文本打逐字时间，Anime Whisper 侧是
`whisper.use_ctc_alignment`（**默认关**）：精度 p90 约 320ms，没到 ±150ms 门槛，所以不设默认。
门槛在 [backlog](../backlog.md) P1-5，细节见 [Qwen 标定](../archive/转录标定-Qwen-2026-11.md) §4。
三份引擎标定记录在 `docs/archive/`（Anime Whisper / Qwen / 中文）。

## 内存生命周期专项（2026-12-12，P0/P1/P2 已落地）

方案与契约表：[plan.md](../sprints/2026-12-memory-lifecycle-and-release/plan.md) §3。落地后必须一直成立的六条：

1. **清理不许 import torch**：唯一出口 `core/mem_cleanup.release_accelerator_memory()`
   （`gc.collect` → `mps.synchronize` → `empty_cache` → malloc 归还），子进程看守在
   `tests/test_memory_lifecycle.py`。**只为一个类型 import `core.transcribe` 也会拉起
   torch**（`core/visual_ocr.py` 白吃过 350–600 MB），类型请从 `core.subtitles` 取。
2. **共享缓存有收口**：对齐层 / 强制对齐 / Silero / WhisperSeg 走 `core/shared_release.py`，
   由 `EngineIdleReleaser` 在最后一个引擎卸完后调用；引擎自己的 `release()` 必须清 `self._vad`。
3. **冷启动不预热 torch**（`KIKUSUB_EAGER_WARMUP=1` 才恢复旧行为）；`POST /api/system/warmup`
   幂等预热，`/api/config` 与 `/api/diagnostics` 未加载时给 `device` 预估 + `device_pending`。
4. **长片峰值与总时长解耦**：Demucs 流式交叉淡化直接写盘；VAD 一结束放手
   `vad_audio` / `vad_level_audio`（`core/vad_audio.py` 的解码只活在跑循环那一帧）。
5. **历史任务结果要裁**：`server/job_retention.py`，最近 4 条完整、更早裁成摘要
   （`result["trimmed"]` 留痕），否则 64 份完整字幕表会常驻几百 MB。
6. **`$effect` 不许读+写同一批状态**：写回走差量纯函数（`chunkPlanInSync()` /
   `subtitleDefaultsPatch()`），**空范围 / 空 patch 必须收敛**。现场
   `effect_update_depth_exceeded` 的两个真根因都是这一形态：无字幕时 `clipSpan()` 的
   `from:1` 与 `EMPTY_CHUNK_PLAN.scopeFrom:0` 永远不等；`reconcileSubtitleDefaults()`
   每次新建 `seen` 对象被无条件写回。

回归：`tests/test_{memory_lifecycle,local_model_unload,server_shutdown}.py`、
`desktop/test/{log-throttle,review-playback-loop,aiChunkPlan,exportSubtitleState}.test.*`。
无窗口复现：逐个点侧栏 10 页后读 `window.__lastError`，必须为 `null`。

## 日语引擎优化路线

依据：[日语引擎优化路线-2026-11.md](../日语引擎优化路线-2026-11.md)。

| 项 | 状态 | 结论 |
| --- | --- | --- |
| P0-2 评测台 | ✅ 入库 | `tools/eval/`（`run_clip.py` / `probe_window.py` / `baseline.json`），素材不随仓库 |
| P0-1 句首提前 | ✅ 完成 | `qwen.vad_onset_pad_ms` 默认 400；whisper 同改法**更差，不启用**；`onset_gate` 只在 A/B 用，不进参数面板 |
| P0-3a 置信度特征 | ✅ 完成 | AUC 全 <0.75（最好 0.703），按止损线**不进 audit**；诊断脚本 `tools/eval/qwen_confidence_diag.py` |
| P1-1 单句复核 | ✅ 完成 | `kind="compare"` 只回文本；`transcribe_window()` + 空闲 180s 卸载 |
| P1-2 对齐 spike / P1-3 词表 | ⬜ 下一步 | 见路线文档 |
| S1–S4 双引擎工作流 | ✅ 完成 | 见 [需求文档](../双引擎复核与工作流-需求-2026-11.md) |

评测数字只在同一解释器内可比（venv 与系统环境的 silero-vad 版本不同，同片 CER 可差 2pt）；
基线卡片都记了 `env` 指纹。
