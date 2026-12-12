# 内存生命周期、释放时机与退出回收 · 深度调研与优化执行方案

> 2026-12-12 · 状态：**Phase 0 / 1 / 2 均已落地并跑绿**（Phase 3 未立项）  
> 执行记录与验收数字见 [`docs/contracts/in-progress.md`](../../contracts/in-progress.md) 的「内存生命周期专项」；
> 两条不再讨论的判断已固化在那里：**清理路径不许 import torch**、**`$effect` 不许读+写同一批状态**。
> 覆盖域：`desktop/main/`（Electron 主进程退出与窗口生命周期）、`server/`（FastAPI sidecar 关机/会话/任务缓存）、`core/`（ASR/VAD/标点/对齐/Demucs/TTS/本地 LM Studio 模型释放）、`desktop/renderer/`（Svelte 5 渲染进程内存与异常循环治理）。  
> 施工必须遵守 [`AGENTS.md`](../../../AGENTS.md) 全部 14 条红线（尤其是 **§0.5 无窗口铁律** 与 **红线 #11 大文件预算**）以及 [`docs/contracts/desktop-lifecycle.md`](../../contracts/desktop-lifecycle.md)。

---

## 0. 一句话结论与问题全景

用户反馈「**哪怕完全 `⌘Q` 退出软件，占用的内存也完全不会释放**」并非错觉，而是**三类真实缺陷叠加**导致的结果（均已在本机现场 + 源码中逐行取证证实）：

1. **最大元凶（16.16 GB 锁定常驻）**：KikuSub 通过 `core/ai_local_model.py` 自动向本机 LM Studio 发送 `/api/v1/models/load` 加载 27B 大模型（`--ctx-size 2048`，LM Studio 带 `--load-mode mmap+mlock` 锁定为不可换出联动内存），但全仓库**只有加载接口，没有任何卸载接口、空闲卸载、让路卸载或退出卸载**。即使彻底退出 KikuSub，这 16+ GB 仍永久钉死在物理内存中。
2. **`⌘Q` 退出链路存在 5 处缺陷，可导致假退出或孤儿进程**：
   - 当 `outputs/` 下存在任意历史代理或碎字幕时（本机 `outputs/web_proxies/` 现有 3 个历史代理共约 9.7 GB），`before-quit` 强制拦截退出并把控制权交给渲染层 `quit:prompt`；一旦渲染层卡死或陷入异常循环，**所有后续 `⌘Q` 都会被主进程吞掉长达 5 分钟，且超时后执行的是「取消退出」**；
   - `finishQuit()` 与 `before-quit(allowQuit)` 调用异步 `stopSidecar()` 后立刻 `app.quit()`，3 秒强杀定时器挂了 `.unref()` 根本来不及触发，detached 的 `sidecar` 可能带着数 GB 模型残留；
   - `quit:confirm` 先杀 sidecar 再调 `finishQuit()` 刷盘，顺序颠倒（违反 K-1 契约）；
   - `uvicorn` 未配置 `timeout_graceful_shutdown`，`<video>` Range 流或 WebSocket 未断时会拖满 5 秒超时；
   - 渲染层现场正在发生 Svelte `effect_update_depth_exceeded` 死循环，叠加主进程无条件关闭 `backgroundThrottling: false`，导致应用在后台持续狂飙 **170%+ CPU**、占用 ~1 GB 内存并刷爆 25+ MB 日志。
3. **运行期**模型与内存释放存在 6 处系统性漏口：Sherpa-ONNX（FireRed/Parakeet）的 `release()` 压根没释放自身识别器权重；`PunctuationModel` 和 `core/vad.py` 完全没有卸载方法且 Silero VAD 被重复加载最多 4 份；`CtcAlignLayer.unload()` 漏调 `engine.unload()` 和 `gc.collect()`；`Demucs` 的 `finally: release()` 在局部栈帧还握着 `model` 时就跑了 `empty_cache()`，且 `_separate_long()` 实际一次分配高达 3.8 GB 全片数组；各引擎释放均缺少 `torch.mps.synchronize()`；sidecar 启动即强制后台 `import torch`（哪怕用户只做纯字幕核对）。

---

## 1. 给用户的背景科普：怎么看懂 macOS 的「内存没释放」？

在 Apple Silicon（统一内存）的 macOS 活动监视器里，「内存」分四类，排查优化效果时必须区分**真没释放**与**正常 OS 缓存**：

| 活动监视器指标                                | 含义                                                | KikuSub 退出后该变成什么样？                                                                                                                                            |
| -------------------------------------- | ------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **App 内存（Anonymous）**                  | 进程自己申请的堆/模型张量/JS 对象                               | **`⌘Q` 后 3 秒内必须归零**（进程列表里不再有 `KikuSub`、`Electron Helper`、`sidecar`、`ffmpeg`）。如果不归零，说明进程根本没退出或成了孤儿进程。                                                          |
| **联动内存（Wired）**                        | 内核或 `mlock` 钉死在物理内存里、**操作系统绝对不能压缩也不能换出**的内存       | 本机实测 `vm_stat` 高达 **20.24 GB Wired**，核心来源是 LM Studio `llama-server` 的 `--load-mode mmap+mlock`（**16.16 GB**）。**若 KikuSub 退出时不通知 LM Studio 卸载，这 16 GB 会一直钉死。** |
| **已压缩（Compressed）**                    | 内存吃紧时 macOS 把冷数据压缩暂存                              | 当 Wired 吃掉 20 GB 后，系统被迫把其他软件压成 14.88 GB Compressed 并狂写 Swap（本机实测 400 万次 Swapouts）。                                                                            |
| **已缓存的文件（Cached Files / File-backed）** | 读过的 `.safetensors` 权重和 `.mkv/.mp4` 视频留在 OS 文件页缓存里 | **退出后仍存在一段时间是 macOS 正常机制**——只要其他软件要内存，OS 会在毫秒级自动回收，**不算泄漏**（活动监视器底部的「内存压力」保持绿色即可）。                                                                            |

|   |   |   |   |
| - | - | - | - |

> **一句话判断标准**：优化完成并按下 `⌘Q` 后，用终端跑 `ps aux | grep -iE 'kikusub|sidecar|ffmpeg'` 必须 **0 残留**；若使用过本机 LM Studio，LM Studio 面板中对应模型应变为「未加载」，`vm_stat` 的 `Pages wired down` 应立降 ~16 GB。

---

## 2. 现场取证与全栈代码审计清单

### 2.1 本机实测取证（2026-12-12 11:02）

- **正在运行且异常耗能的 KikuSub 实例**（自 00:18 存活 10+ 小时）：
  - `KikuSub` 主进程（PID 82267）：181 MB RSS，7.7% CPU；
  - `Electron Helper (Renderer)`（PID 82382）：**570 MB RSS，170.6% CPU**（累计 1056 分钟 CPU 时间）；
  - `sidecar --port 0`（PID 82383）：91 MB RSS，38.0% CPU（累计 231 分钟 CPU 时间）；
  - `NetworkService`（PID 82380）+ `GPU Process`（PID 82379）+ `AudioService`（PID 82422）：合计 146 MB RSS，16% CPU；
  - 日志目录 `~/Library/Application Support/KikuSub/outputs/logs/` 已被同一条 `Uncaught Error: https://svelte.dev/e/effect_update_depth_exceeded` 写满 6 个轮转文件共 **25+ MB**（每分钟按 `logBudget=30` 持续冲击 `/api/log`，同时 `main.log` 无节流每 2ms 写一行）。
- **本机 LM Studio 残留模型**：
  - `llama-server`（PID 84109）：自前一日 01:11 常驻 **34+ 小时**，**16.16 GB RSS（32.1% 总内存）**，启动参数含 `--ctx-size 2048`（对应 KikuSub `DEFAULT_CONTEXT = 2048`）与 `--load-mode mmap+mlock`。
- **整机 `vm_stat`（48 GB 机型，页大小 16 KB）**：
  - `Pages wired down`: `1,326,269` ≈ **20.24 GB**；
  - `Pages occupied by compressor`: `974,997` ≈ **14.88 GB**；
  - `Swapouts`: `4,003,578`。

### 2.2 全栈源码逐项缺陷表（含精确文件与行号）

#### A. 退出链路与进程生命周期（P0）

| 编号      | 位置                                                                                                         | 现状问题                                                                                                                         | 危害                                                          |
| ------- | ---------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------- |
| **A-1** | `core/ai_local_model.py`（全 216 行）<br />`core/ai_local_batch.py:380-429`<br />`server/routes_ai.py:600-630` | 只有 `load()`，无公开 `unload()`，无路由、无 UI 卸载按钮；批处理结束、空闲、切重型 ASR、`⌘Q` 退出均不卸载 LM Studio 模型                                           | **16+ GB 联动内存永久钉死，退出 KikuSub 也不释放**                         |
| **A-2** | `desktop/main/main.cjs:1018-1037, 1740-1763`                                                               | 存在临时文件时 `before-quit` 拦截并等待渲染层 `quit:prompt`，无渲染层 ACK 超时，5 分钟超时后反而**取消退出**；期间再按 `⌘Q` 被 `quitFlow` 直接吞掉                       | 渲染层卡死/异常循环时 `⌘Q` 彻底失灵，软件在后台无限烧内存和 CPU                       |
| **A-3** | `desktop/main/main.cjs:648-667, 996-1010, 1731-1738`                                                       | `finishQuit()` 和 `before-quit(allowQuit)` 只调异步 `stopSidecar()`（3s SIGKILL 定时器带 `.unref()`）便立刻 `app.quit()`，不等待进程树退出          | Electron 先退出导致 SIGKILL 定时器蒸发，detached `sidecar` 成为孤儿进程继续占内存 |
| **A-4** | `desktop/main/main.cjs:1521-1546`                                                                          | `quit:confirm` 先 `await stopSidecarAndWait(5000)` 杀掉 sidecar，再在 `finally` 中调用 `finishQuit()` -> `flushWorkspaceBeforeQuit()` | 违反 K-1 两阶段刷盘契约，主动刷盘请求永远打向已死端口                               |
| **A-5** | `server/__main__.py:268-278`                                                                               | `uvicorn.Config` 未设 `timeout_graceful_shutdown`                                                                              | 视频 Range 流或 WebSocket 未断开时，SIGTERM 优雅退出无限挂起，每次退出必撞 5 秒强杀超时  |
| **A-6** | `server/app.py:91-128`                                                                                     | `_lifespan` 退出只调用了 `app.state.tts.close()`，未停止 `jobs.idle` 巡检线程，未卸载 ASR/VAD/对齐器/本地模型                                         | 退出收尾不完整，关机时后台巡检线程仍可能与卸载竞态                                   |

#### B. 模型与运行期内存释放（P1）

| 编号      | 位置                                                                                                                                             | 现状问题                                                                                                                                                                                                                                                    | 危害                                                                                                           |
| ------- | ---------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| **B-1** | `core/sherpa_asr.py:250-258`                                                                                                                   | `release()` 仅调用了 `forced_aligner.LAYER.unload()`，**完全未清空 `self._recognizer`、`self._recognizer_key`、`self._vad` 及关联的标点模型**                                                                                                                               | FireRedASR2 (~1.2 GB) / Parakeet (~640 MB) 一旦加载永不释放，即便 `EngineIdleReleaser` 超时调用 `release_engine()` 也释放 0 字节 |
| **B-2** | `core/punctuation.py:160-244`                                                                                                                  | `PunctuationModel` 没有 `unload()` / `release()` 方法，且 ONNXRuntime 默认开启 CPU Memory Arena                                                                                                                                                                   | 162 MB 模型 + ORT Arena 永久常驻                                                                                   |
| **B-3** | `core/vad.py:70, 428-459`<br />`core/transcribe.py` / `core/qwen_ctc.py` / `core/sherpa_asr.py`                                                | ① `_silero_model` 与 `_whisperseg_bundle` 无任何卸载函数；② 三个引擎各自 `load_silero_vad()` 持有独立 `self._vad`，加上 `core/vad.py` 共可加载 4 份 Silero，且所有引擎的 `release()/unload()` 均不清理 `self._vad`                                                                            | WhisperSeg (~200 MB ONNX) + 多份 Silero 永久常驻                                                                   |
| **B-4** | `core/align_layer.py:58-81`                                                                                                                    | ① `unload()` 只写 `self._engine = None`，未调 `engine.unload()`、未 `gc.collect()`、未 `torch.mps.synchronize()`；② 新建了独立 `QwenCtcEngine()`，不走 `EngineIdleReleaser`                                                                                               | 4.3 GB MPS 对齐模型极易在 `empty_cache()` 时未被 GC，导致缓存未归还                                                            |
| **B-5** | `core/separate.py:399-400, 487-522`                                                                                                            | ① `separate_to_wav()` 的 `finally: release()` 执行时，局部变量 `model` 和 `vocals` 仍在函数栈帧里存活，导致 `release()` 内 `gc.collect()` + `mps.empty_cache()` 根本无法回收模型；② `_separate_long()` 一次性分配 `acc(2, total_frames)` + `weight(total_frames)`，2 小时影片直接吃掉 **3.81 GB** RAM | 人声分离峰值暴涨近 4 GB，且用完后 MPS 显存不能立刻回收                                                                             |
| **B-6** | `core/transcribe.py:1767-1785`<br />`core/qwen_ctc.py:1500-1520`<br />`core/forced_aligner.py:318-332`<br />`core/tts/clone_engine.py:203-218` | 卸载时缺少 `torch.mps.synchronize()`（MPS 异步队列未排空前 `empty_cache()` 释放不全）；缺少统一释放收口与内存诊断查询接口                                                                                                                                                                    | 单引擎 3–6 GB 卸载后常残留大量 MPS 缓存                                                                                   |
| **B-7** | `server/app.py:66-95`                                                                                                                          | sidecar 启动即起后台线程 `_warmup` 强制 `import core.pipeline` 拉起 `torch` / `transformers`                                                                                                                                                                        | 仅打开软件核对/编辑/导出已有字幕的用户，启动瞬间就白吃 350–600 MB 常驻内存                                                                 |
| **B-8** | `core/transcribe.py:1810-1940`（及 `qwen_ctc.py` 同类路径）                                                                                           | `separate_vocals (vad_only)` 时，`audio` + `vad_audio` + `vad_level_audio` 三份全片 float32 数组（2h 影片约 1.38 GB）在整个 ASR 解码循环期间一直挂在栈帧上，而 VAD 在前 2 秒就已结束                                                                                                          | 长片转写平白多占 ~900 MB 内存长达数十分钟                                                                                    |
| **B-9** | `server/jobs.py:35, 2451-2459`<br />`core/audio_cache.py:303`<br />`server/sessions.py:67`                                                     | ① `JOB_RETENTION = 64` 保留 64 份完整 `job.result`（含全部字幕/表格/质检/报告/急救候选）；② `audio_cache._PEAK_CACHE` 无上限增长；③ 缺乏内存状态诊断接口与手动「释放模型内存」入口                                                                                                                          | 长时间连续处理多部影片后 Python 堆持续膨胀                                                                                    |

#### C. 渲染层与 Electron 主进程内存/CPU 治理（P2）

| 编号      | 位置                                                                                                       | 现状问题                                                                                                                             | 危害                                                   |
| ------- | -------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------- |
| **C-1** | `desktop/main/main.cjs:828`                                                                              | `backgroundThrottling: false` 对全部正式版用户无条件开启（原本仅为 `--screenshot` 截图服务）                                                            | 最小化、切到后台或隐藏窗口后，渲染进程永不节流，持续消耗电量/CPU/内存                |
| **C-2** | `desktop/renderer/src/views/ReviewView.svelte:559-606`                                                   | `bindVideo` 启动永久 60fps `requestAnimationFrame(tick)` 循环，暂停、切到其他 Tab（`App.svelte:130` Keep-Alive 永不卸载）、隐藏窗口时仍 60fps 空转            | 空闲态持续占用 CPU 与 GPU 合成预算                               |
| **C-3** | `desktop/main/main.cjs:871-876`<br />`desktop/renderer/src/lib/api.ts:1223-1251`                         | ① `main.cjs` 的 `console-message` 无任何限流/去重；② `api.ts` 的 `logEvent` 无相同错误指纹退避去重；③ 现场存在 Svelte 5 `effect_update_depth_exceeded` 死循环 | 一次前端异常直接打爆 170% CPU、570 MB RSS 与 25+ MB 日志           |
| **C-4** | `desktop/renderer/src/App.svelte:130`<br />`desktop/renderer/src/components/export/ExportMonitor.svelte` | 切页 Keep-Alive 导致 `ReviewView` 与 `ExportMonitor` 两个 `<video>` 解码实例长期同时保活；换片或切离导出页未释放非活跃视频解码缓冲                                     | Chromium GPU Process + Renderer 长期持有双路视频解码帧缓存（数百 MB） |

---


## 3. 核心设计原则：什么内存、什么时候必须释放？

在动手改代码前，先把「**释放时机契约**」定死，后续所有代码和测试都以这张表为准：

| 时机（Lifecycle Event） | 必须执行什么释放动作？ | 硬性指标 / 约束 |
| --- | --- | --- |
| **1. 应用冷启动（仅核对/编辑/导出）** | **不预热加载 PyTorch / transformers / 任何模型**；仅在用户切换到「转写」页、触发转写、或进入依赖设备的探测时按需懒加载 | 冷启动仅打开核对台时，sidecar RSS 保持轻量化（不提前吃入 400+ MB torch） |
| **2. 单次任务阶段内（Intra-job）** | ① Demucs 分离流式写盘，完成立刻释放局部变量与模型再归还 MPS；② VAD 切分完成后立刻释放 `vad_audio` / `vad_level_audio`；③ Whisper+CTC 对齐时遵循「先卸 Whisper → 再载对齐器 → 对齐完立刻卸对齐器」 | 禁止同一任务内两份重型模型或多余全片音频数组叠加驻留 |
| **3. 跨模型切换 / 重型任务启动前（Pre-emption）** | ① 启动任一 ASR 引擎前：`release_others(keep=当前引擎)` + 卸载 TTS 克隆模型 +（若启用互斥策略）卸载本地 LM Studio 模型；② 启动人声分离前：卸载全部 ASR + TTS；③ 启动本地 LM Studio 批处理前：卸载全部 ASR + TTS（防止 5 GB ASR + 16 GB LLM 撞爆内存） | 同一时刻本机最多只驻留 **1 个** GB 级大模型 |
| **4. 任务结束后空闲超时（Idle Reclaim）** | ① ASR 引擎（含 Whisper / Qwen / FireRed / Parakeet + FireRedPunc + ForcedAligner）+ WhisperSeg/Silero VAD：空闲 **180 秒**（`KIKUSUB_ASR_IDLE_SECONDS` 可配）全量卸载；② TTS OmniVoice：空闲 **300 秒**卸载；③ 本机 LM Studio 模型（仅限由 KikuSub 加载或用户勾选托管）：空闲 **300 秒**（`KIKUSUB_LOCAL_LLM_IDLE_SECONDS` 可配，默认开启，设置页可关）自动调用 `/api/v1/models/unload` 卸载 | 租约（`hold()`）期间绝不误卸；连续单句复核/仲裁不会频繁冷启动 |
| **5. 用户主动释放（Manual Escape Hatch）** | 设置页「运行环境 / 本机总览」与「本地模型」面板提供实时内存状态（当前已加载模型清单 + 进程 RSS）及**「立即释放模型内存」**按钮（`POST /api/system/release-memory`） | 一键清掉所有空闲模型（ASR / VAD / 标点 / 对齐 / TTS / 可选 LM Studio）并归还 MPS 缓存 |
| **6. 切页 / 换片 / 窗口隐藏（UI Idle）** | ① 暂停或切离核对台停止 60fps `rAF`；② 窗口隐藏/最小化恢复 Chromium 正常 `backgroundThrottling`；③ 切离导出页暂停并释放导出监看 `<video>` 的重解码缓冲 | 后台空置时 Renderer CPU < 1% |
| **7. `⌘Q` / 关窗退出（Guaranteed Quit）** | ① **绝对不可卡死**：`quit:prompt` 增加渲染层 1.5s ACK 超时，无响应自动切原生 `dialog` 兜底；**2 秒内连按两次 `⌘Q` 触发强制立刻退出**（保留全部临时文件，绝不卡死用户）；② 正确顺序：**`flushWorkspaceBeforeQuit(1500ms)` → 可选同步卸载 KikuSub 加载的 LM Studio 模型（硬超时 2000ms）→ `stopSidecarAndWait(4000ms)`（SIGTERM → 2s 后强制 SIGKILL 整棵进程组）→ 删除未勾选临时文件 → `app.exit(0)`** | **任何路径退出后 4 秒内，进程树 0 残留、LM Studio 托管模型已卸载** |

---

## 4. 分阶段可执行改造清单（面向 DeepSeek 逐步施工）

> **⚠️ 给执行 Agent（DeepSeek）的强制前置约束（必读）**：
> 1. **禁止直接在 `main` 分支修改**：先 `git checkout -b fix/memory-lifecycle-and-release`。
> 2. **无窗口铁律（`AGENTS.md §0.5`）**：全过程**严禁**执行 `npx electron .`、`npm start`、`desktop/run.sh`、`open *.app`、`rebuild.sh --open`。所有验证走 `pytest`、`node --test`、`npm run check`、`npm run check:svelte`、`tools/check/tier.sh` 或 `--screenshot` 静默模式。
> 3. **红线 #11 大文件预算（`tests/test_big_file_budget.py`）**：以下文件当前**已精确顶到预算上限，多加 1 行都会导致 CI 红灯**：
>    - `desktop/main/main.cjs`（1769/1769）
>    - `core/transcribe.py`（2289/2289）
>    - `core/qwen_ctc.py`（1786/1786）
>    - `core/ai_local_batch.py`（2177/2177）
>    - `server/routes_ai.py`（3227/3227）
>    - `server/jobs.py`（2471/2471）
>    - `server/sessions.py`（2121/2121）
>    - `desktop/renderer/src/lib/api.ts`（3214/3214）
>    - `desktop/renderer/src/lib/store.svelte.ts`（2986/2986）
>    - `desktop/renderer/src/views/ReviewView.svelte`（1769/1769）
>    **硬要求**：修改上述任一文件前，**必须先把新逻辑（或本轮涉及的旧逻辑）抽到新建的独立模块中**，原文件仅做极薄接线并确保总行数 `<= BUDGET`；若某大文件缩减超过 100 行，同步下调 `tests/test_big_file_budget.py` 里的 `BUDGET`。
> 4. **红线 #1 内核边界**：`core/` 内新增模块禁止 import `fastapi` / `uvicorn` / `starlette` / `gradio`。
> 5. **红线 #3 外部命令**：禁止裸 subprocess，统一走 `core.procutil` 与 `core.paths.ffmpeg_bin()`。
> 6. **按层拆 Commit**：每个 Phase 按 `core,server` / `desktop` / `docs` 分开提交，每完成一个 Phase 必须跑绿对应验收命令再进下一 Phase。

---

### Phase 0（P0）：彻底修好 `⌘Q` 退出链路与 LM Studio 16 GB 模型卸载（最高优先级）

**目标**：确保按下 `⌘Q` 后 **100% 稳定退出、0 残留进程、0 挂死、且 KikuSub 拉起的 LM Studio 大模型被卸载释放**。

#### 任务 0.1：抽离 Electron 退出与 sidecar 生命周期模块，根治 4 处退出缺陷
- **先抽模块（遵守红线 #11，让 `main.cjs` 净缩减 ~200 行）**：
  - 新建 `desktop/main/sidecarLifecycle.cjs`：封装 `killProcessGroup`、`processGroupAlive`、`killSidecarTree`、`stopSidecar`、`stopSidecarAndWait`、`flushWorkspaceBeforeQuit`、`unloadLocalModelBeforeQuit`。
  - 新建 `desktop/main/quitCoordinator.cjs`：纯状态机 + 可注入依赖，管理 `before-quit` / `window-close` / `quit:prompt` / `quit:confirm` / `quit:cancel` / 强制退出全流程（方便 `node --test` 单元测试覆盖）。
- **必须修复的 5 个关键逻辑**：
  1. **修复 `quit:confirm` 顺序（恢复 K-1 契约）**：严格按以下顺序串行执行，禁止在 `finishQuit()` 中二次发请求或丢弃等待：
     `beginQuitTeardown()` → `await flushWorkspaceBeforeQuit(1500)` → `await unloadLocalModelBeforeQuit(2000)` → `await stopSidecarAndWait(4000)` → `deleteCleanupCandidates(...)` → `app.exit(0)`。
  2. **修复 `stopSidecarAndWait` 与 `before-quit(allowQuit)` 绝不放跑孤儿进程**：
     - 取消「只发 `stopSidecar()` 不等就 `app.quit()`」的路径；所有退出分支（无临时文件、确认清理、无窗口兜底、`captureAndQuit`）统一收口到同一个 `executeFinalQuit()` 协程，**必须 `await stopSidecarAndWait(4000)` 后再调用 `app.exit(0)`**；
     - `stopSidecarAndWait()` 内的 SIGKILL 升级间隔从 `3000ms` 缩短到 `2000ms`，且在 `stopSidecarAndWait` 期间保持定时引用（不提前 `.unref()` 导致进程提前退出），超时后**同步补发一次 `killSidecarTree(child, 'SIGKILL')`** 再 `resolve()`。
  3. **修复 `quit:prompt` 渲染层假死吞掉 `⌘Q`**：
     - 发送 `quit:prompt` 后要求渲染层在 **1500ms** 内回发 `quit:ack`（或在 `preload.cjs` / `App.svelte` 收到 `quit:prompt` 立即回调）；
     - 若 1500ms 未收到 `quit:ack`（说明渲染层卡死或处于死循环）：**立刻跳过渲染层模态框**，主进程保留全部临时文件（遵循「无人确认不删文件」契约），直接走 `executeFinalQuit()` 彻底退出！
     - **双击 `⌘Q` 逃生舱**：在 `quitFlow` 弹出期间若用户在 2 秒内再次触发 `before-quit`（二次 `⌘Q`），直接取消模态框、保留全部临时文件并执行 `executeFinalQuit()`，绝不允许用户被锁死在退不出的状态。
  4. **新增 `unloadLocalModelBeforeQuit(timeoutMs = 2000)`**：
     - 退出阶段在 `flushWorkspaceBeforeQuit` 之后、`stopSidecarAndWait` 之前，向 sidecar 发 `POST /api/ai/local-model/unload`（body: `{"reason": "quit", "managed_only": true}`，硬超时 2000ms，任何失败静默吞掉绝不阻塞退出）。
  5. **收尾阶段给 `uvicorn` 加上优雅关闭上限**：
     - 修改 `server/__main__.py:268-278`：`uvicorn.Config(..., timeout_graceful_shutdown=1.5)`，确保 `<video>` Range 流或 WebSocket 长连接不会让 sidecar 在收到 SIGTERM 后无限挂起。
     - 修改 `server/app.py:91-128`：`_lifespan` 退出阶段补充 `app.state.jobs.shutdown()`（停止 `EngineIdleReleaser` 巡检线程并释放全部已加载模型）。

#### 任务 0.2：补全本地 LM Studio 模型卸载与生命周期托管（解决 16.16 GB 常驻）
- **改造 `core/ai_local_model.py`**（仅 216 行，不在大文件预算表内）：
|  |  |
| --- | --- |
  1. 新增 `unload(base_url: str, model: str = "", *, instance_ids: list[str] | None = None, timeout: float = 15.0) -> dict`：
     - 同样强校验 `is_loopback(base_url)`；
     - 查询 `/api/v1/models`，定位目标 `model`（或指定的 `instance_ids`）的所有 `loaded_instances`，逐一 `POST /api/v1/models/unload`；
     - 返回 `{"ok": True, "unloaded": [...], "already_unloaded": bool}`；LM Studio 未启动或连接被拒时优雅返回 `{"ok": True, "unloaded": [], "reason": "not_running"}`（绝不报错阻断退出）。
  2. 新增轻量**托管状态记录器**（`core/local_model_idle.py`，新建模块）：
     - 仅跟踪**由 KikuSub 主动触发加载（或正在使用）的 loopback LM Studio 模型**（记录 `base_url`, `model`, `instance_id`, `last_used`, `in_use` 租约计数）；
     - 遵循与 `EngineIdleReleaser` 相同的 `hold()` 租约语义：
       - 本地批处理 / 单句仲裁 / 看图期间 `hold()`，绝不中途卸载；
       - 任务完成后重新计时，空闲超过 `KIKUSUB_LOCAL_LLM_IDLE_SECONDS`（默认 **300 秒**，可通过设置开关关闭）自动调用 `ai_local_model.unload()`；
       - 启动重型 ASR / 人声分离任务前（通过 `on_heavy_job` 钩子），若设置了「重型任务前释放本地模型（默认开）」，主动卸载给 ASR 让出 16 GB 统一内存；
       - `⌘Q` 退出时，`managed_only=True` 只卸载 KikuSub 托管加载的模型（若用户在 KikuSub 外独立用 LM Studio 跑别的模型，不误杀！同时提供手动「强制卸载当前配置模型」按钮）。
- **新增后端路由（注意 `server/routes_ai.py` 已满 3227 行，严禁直接往里塞！）**：
  - 新建 `server/routes_memory.py` 并注册到 `server/app.py`：
    - `POST /api/ai/local-model/unload`（支持 `managed_only: bool = False`，UI 手动点击传 `False`，退出自动调用传 `True`）；
    - `GET /api/system/memory`（返回当前 sidecar RSS、macOS 物理/可用内存、已加载模型列表 `[asr, vad, punc, aligner, demucs, tts, local_llm]` 及各自空闲倒计时）；
    - `POST /api/system/release-memory`（一键立即释放全部空闲模型 + 可选卸载本地模型，返回释放前后 RSS 对比）。
- **改造 `desktop/renderer/src/components/settings/ai/LocalModelPanel.svelte`**：
  - 当 `aiState.localModel.loaded === true` 时，在「加载 / 重载」旁增加**「卸载释放内存」**按钮（调用 `POST /api/ai/local-model/unload`），卸载后刷新状态为「未加载」并 toast 提示释放完成。
  - 在 `core/settings.py` 增加可选配置项：`auto_unload_local_llm_on_quit: true`、`local_llm_idle_seconds: 300`（兼容旧 `settings.json`，缺省走默认值）。

#### Phase 0 验收标准（必跑必绿）
1. 新增单测 `desktop/test/quit-coordinator.test.cjs`：覆盖「无临时文件正常退」「有临时文件确认退（验证 flush → unload → stopSidecar → delete 严格顺序）」「渲染层无 ACK 1.5s 超时兜底退」「2 秒内双击 `⌘Q` 强制退」「`stopSidecarAndWait` 进程组超时后必发 SIGKILL」。
2. 新增单测 `tests/test_local_model_unload.py`：mock LM Studio REST v1，验证 `unload()`、空闲超时自动卸载、`hold()` 租约保护、`managed_only=True` 不误杀非托管实例、LM Studio 未启动时优雅返回。
3. 新增单测 `tests/test_server_shutdown.py`：验证 `uvicorn.Config` 含 `timeout_graceful_shutdown` 且 `_lifespan` 关闭时停止巡检线程并释放模型。
4. 运行 `python -m pytest tests/test_big_file_budget.py tests/test_core_boundary.py tests/test_import_graph.py tests/test_no_window_policy.py` 全绿；`node --test desktop/test/quit-coordinator.test.cjs desktop/test/files.test.cjs` 全绿。

---


### Phase 1（P1）：补齐 Python 内核全部模型释放缺口与运行期峰值优化

**目标**：让「每一个加载进内存的模型都有唯一、彻底、可验证的释放路径」，并消除长片处理期间的 GB 级无效内存峰值。

#### 任务 1.1：建立统一加速器清理与模型生命周期总管（新建 `core/mem_cleanup.py`）
- 新建 `core/mem_cleanup.py`（纯内核模块，零 FastAPI 依赖）：
  - `release_accelerator_memory(*, force_malloc_trim: bool = True) -> dict`：
    1. 连续执行两次 `gc.collect()`（清掉含 `__del__` 的循环引用残渣）；
    2. 若 `torch` **已在 `sys.modules` 中**（⚠️ 切忌为了清理反而 `import torch`！）：
       - MPS 可用时：先 `torch.mps.synchronize()` 再 `torch.mps.empty_cache()`；
       - CUDA 可用时：先 `torch.cuda.synchronize()` 再 `torch.cuda.empty_cache()`；
    3. macOS 上可选通过 `ctypes` 温和调用 `malloc_zone_pressure_relief(None, 0)`（包在 `try/except` 中，失败静默忽略），促使 `libmalloc` 把空余页归还 OS；
    4. 返回当前进程 RSS（通过 `resource.getrusage` 或 `ps`/mach task_info，不引入 psutil）。
  - `process_rss_mb() -> float`：准确获取当前 Python 进程实际物理驻留内存（macOS 上推荐用 `ctypes` 调 `mach_task_self()` + `task_info(MACH_TASK_BASIC_INFO)` 读取实时 `resident_size`，比 `ru_maxrss` 仅报历史峰值准确得多！）。
  - 在 `server/__main__.py` 启动早期（`import torch` 之前）设置安全保守的 MPS 环境变量默认值（仅 `os.environ.setdefault`，不覆盖用户自定义）：
    - `PYTORCH_MPS_HIGH_WATERMARK_RATIO`（评估后按实测设稳妥值或保持 PyTorch 默认并依赖 `synchronize + empty_cache`，⚠️ 注意：PyTorch 某些版本设过低会导致 OOM，设 `0.0` 会关闭上限反而更危险；建议**不强行设死 `0.0`**，而是先用 `synchronize + empty_cache` + 空闲全量卸载，并在实测基准里记录 MPS 回收前后真实 `resident_size`）。

#### 任务 1.2：逐一堵死 6 个模型卸载漏口
1. **修复 `core/sherpa_asr.py:250-258`（漏口 #1：FireRed / Parakeet 永不卸载）**：
   - 在 `release()` 中加锁（与 `load()` 共用锁）彻底置空：
     ```python
     self._recognizer = None
     self._recognizer_key = None
     self._vad = None
     ```
   - 同时调用关联标点模型（见下条）与 `forced_aligner.LAYER.unload()`，最后调用 `mem_cleanup.release_accelerator_memory()`。
   - 检查 `core/sherpa_asr.py` 持有 `PunctuationModel` 的属性（若有），一并调用其 `unload()`。
2. **修复 `core/punctuation.py:160-244`（漏口 #2：FireRedPunc 无卸载接口）**：
   - 新增 `PunctuationModel.unload(self) -> None`：在 `_LOAD_LOCK` 内置空 `self._session = None`、`self._tokenizer = None`，并调用 `mem_cleanup.release_accelerator_memory()`。
   - 在 `_create_session()`（`core/punctuation.py:145`）中配置 `options.enable_cpu_mem_arena = False`（实测 162 MB 标点模型短文本推理速度影响极微，但彻底避免 ORT Arena 长期锁内存）。
3. **修复 `core/vad.py` 与三引擎 Silero VAD 重复加载（漏口 #3）**：
   - 在 `core/vad.py` 新增 `release() -> bool`：在 `_lock` 内置空 `_silero_model = None`、`_whisperseg_bundle = None`，并调用 `mem_cleanup.release_accelerator_memory()`。
   - 在 `_load_whisperseg()`（`core/vad.py:450`）中配置 `opts.enable_cpu_mem_arena = False`。
   - 让 `transcribe.py`、`qwen_ctc.py`、`sherpa_asr.py` 复用 `core.vad._load_silero()`（或提供公开 `core.vad.get_silero()`）代替各自再调一遍 `load_silero_vad()`，消除 4 份重复驻留；并在各引擎 `release()`/`unload()` 中清空 `self._vad = None`。
   - 当 `EngineIdleReleaser` 卸载最后一个活跃 ASR 引擎（或 `release_now()`）时，顺带调用 `core.vad.release()` 与 `core.align_layer.LAYER.unload()` 与 `core.forced_aligner.LAYER.unload()`。
4. **修复 `core/align_layer.py:71-81`（漏口 #4：4.3 GB 对齐器卸载失效）**：
   - 在 `_LAYER_LOCK` 内先 `engine = self._engine; self._engine = None`，若 `engine is not None` 则**显式调用 `engine.unload()`**，再 `del engine` + `mem_cleanup.release_accelerator_memory()`。
5. **修复 `core/separate.py:387-526`（漏口 #5：Demucs 栈帧钉住 + 3.81 GB 全片数组）**：
   - **修复栈帧钉住**：将 `model = None`、`vocals = None`、`data = None` 显式置空**后再**进入 `finally: release()`（或将分离核心抽成内部函数 `_run_separation(...)`，保证其栈帧在 `finally: release()` 之前已彻底销毁）。
   - **消除 3.81 GB 峰值**：将 `_separate_long()` 从「全片 `np.zeros((2, total_frames))` + `weight`」改为**流式交叉淡化写盘**：
     - 直接打开 `sf.SoundFile(str(out), mode="w", samplerate=SAMPLE_RATE, channels=2, subtype="PCM_16")`；
     - 内存中仅保留上一块末尾 `overlap_frames`（2 秒 ≈ 700 KB！）的 `tail_buf`，每解完一块就与 `tail_buf` 线性交叉淡化、立刻写入磁盘、并立即丢弃本块数组；
     - **内存占用从 3.81 GB（2h 影片）降为恒定 < 25 MB**，与影片总时长彻底解耦！
     - ⚠️ 必须写数值等价单测，验证流式交叉淡化输出与原算法最大绝对误差 `< 1e-4`（PCM16 量化精度内完全一致）。
6. **统一 `transcribe.py` / `qwen_ctc.py` / `forced_aligner.py` / `tts/clone_engine.py` 释放收口（漏口 #6）**：
   - 全部改调 `core.mem_cleanup.release_accelerator_memory()`（保证每次都 `gc.collect()` + `torch.mps.synchronize()` + `torch.mps.empty_cache()`）；
   - 注意遵守红线 #11：`transcribe.py`、`qwen_ctc.py` 净行数不得增加（把重复的 `gc + mps` 块替换为 1 行 `release_accelerator_memory()` 反而净减行数！）。

#### 任务 1.3：消除冷启动强制加载 PyTorch 与长片转写期三份音频驻留
1. **去掉 `server/app.py:95` 启动即 `_warmup` 强制 `import torch`**：
   - 改为**按需懒预热**：增加轻接口 `POST /api/system/warmup`（或仅在用户首次切换到「转写」视图、点选引擎、或提交转写任务时触发一次异步预热，幂等）；
   - 设置页 `/api/config` 的 `device` 在未导入 torch 时返回 `"lazy"`（或通过 `platform.machine() == "arm64" and sys.platform == "darwin"` 零开销预估显示「Apple Silicon（按需加载）」，真正加载后再显示精确 `"mps"`/`"cpu"`）。
   - 确认不影响现有测试（若测试依赖启动后 `app.state.device`，在 `server/config.py` 支持 `KIKUSUB_EAGER_WARMUP=1` 兼容）。
2. **VAD 完成后立刻释放 `vad_audio` 与 `vad_level_audio`**：
   - 在 `core/transcribe.py:1858-1940`（及 `core/qwen_ctc.py` 对应位置）：将 `vad_audio`、`vad_level_audio`、`vad_ref` 在 `clamp_stamps_to_audio` 完成后显式解除引用（避免在 `transcribe_file` 外层栈帧里再挂一份副本！建议将解码+VAD 收口成一个辅助函数，返回 `(audio, segments, vad_meta)`，这样 `vad_audio` / `vad_level_audio` 随辅助函数返回自动销毁，还可顺带给 `transcribe.py` 减行数！）。
3. **收紧后端缓存驻留上限**：
   - `server/jobs.py`：历史已结束任务超过最近 **4 条**时，保留元信息（`id/kind/status/created_at/finished_at/message`），将 `job.result` 裁剪为轻量摘要（丢弃占内存的完整 `cues`/`table`/`audit_payload`/`rescue` 大字段），确保不破坏 `latest_completed()` 与报告读取（最近 4 条保持完整；若 `result` 在磁盘有落盘则按需读盘）。
   - `core/audio_cache.py:303`：将 `_PEAK_CACHE` 从无界 `dict` 改为容量上限 64 的 LRU（`OrderedDict`）。
   - 核实 `server/jobs.py` 中本地 LM Studio 批处理启动前也触发 `self._idle.release_now("本地模型任务开始")` + `self._on_heavy_job("local_batch")`（确保 ASR / TTS 与本地 16 GB LLM 绝不同时驻留！）。

#### Phase 1 验收标准（必跑必绿）
1. 新增单测 `tests/test_memory_lifecycle.py`：
   - 覆盖 `SherpaAsrEngine.release()` 置空 `_recognizer` / `_vad`；
   - 覆盖 `PunctuationModel.unload()`；
   - 覆盖 `core.vad.release()`；
   - 覆盖 `CtcAlignLayer.unload()` 确实调用底层 `engine.unload()`；
   - 覆盖 `core.separate._separate_long()` 流式写盘与旧算法数值等价（max abs diff < 1e-4），且 `finally` 释放前局部模型引用已清空；
   - 覆盖 `mem_cleanup.release_accelerator_memory()` 在未导入 torch 时**不会**意外触发 `import torch`（断言 `"torch" not in sys.modules`！）；
   - 覆盖 `GET /api/system/memory` 与 `POST /api/system/release-memory`。
2. 跑 `bash tools/check/tier.sh l1` 及 `tests/test_big_file_budget.py` 全绿。

---

### Phase 2（P2）：根治渲染层死循环、后台空转与双 `<video>` 内存驻留

**目标**：彻底解决现场 **170% CPU / 570 MB Renderer RSS / 25 MB 错误日志风暴**，并把后台闲置功耗与前端内存压到健康水平。

#### 任务 2.1：定位并根治 Svelte 5 `effect_update_depth_exceeded` 死循环 + 日志熔断
1. **根因排查与修复**：
   - 用无窗口取证脚本（`--screenshot` + `KIKUSUB_DEV_EVAL="JSON.stringify(window.__lastError)"`）在开发态（带 sourcemap）复现并精确抓取 `effect_update_depth_exceeded` 的完整源码堆栈；
   - 同步静态审计并消除以下高危「`$effect` 内同时读+写同一响应式状态未加 `untrack`」模式：
     - `desktop/renderer/src/components/export/ExportTrimTimeline.svelte:149-169`（`peaksMediaId` / `viewSpan` 同步写）及 `133-143`（`segments` → `setView`）；
     - `desktop/renderer/src/components/export/ExportMonitor.svelte:127-139`（`ResizeObserver` 回调直接改 `boxW`/`boxH` 触发容器重排再触发 `ResizeObserver`：需加 `if (nextW === boxW && nextH === boxH) return;` 守卫并用 `rAF` 节流）；
     - `desktop/renderer/src/views/ExportView.svelte:410-426`（`reconcileExportLangWith` / `exportSubtitle.lang`）；
     - `desktop/renderer/src/App.svelte:132-136`（`visitedViews` 读写，改用 `untrack(() => visitedViews.has(view))`）；
     - 全局扫一遍所有 138 处 `$effect(`，确保**任何 `$effect` 中对自身依赖的写操作均包在 `untrack()` 中或先做值相等短路**。
2. **双端日志熔断（防止单次前端 bug 演变成 CPU/磁盘风暴）**：
   - `desktop/main/main.cjs:871-876`（逻辑抽到新建 `desktop/main/logThrottle.cjs`）：对 `console-message` 按消息文本去重 + 滑动窗口限流（同消息 10 秒内最多写 3 条，其余折叠为 `[suppressed N duplicates]`）；
   - `desktop/renderer/src/lib/api.ts:1223-1241`（抽到 `desktop/renderer/src/lib/logThrottle.ts`）：`logEvent` 增加同 `event + message` 指纹退避（60 秒内重复异常只发首条 + 汇总计数）。

#### 任务 2.2：关闭生产环境 `backgroundThrottling: false` 与暂停态 60fps `rAF` 空转
1. **`desktop/main/main.cjs:828`**：
   - 将 `backgroundThrottling: false` 改为 **`backgroundThrottling: !SHOT_PATH`**（仅 `--screenshot` 透明取证模式禁用节流；正常生产窗口被遮挡/最小化时恢复 Chromium 原生节流）。
2. **`desktop/renderer/src/views/ReviewView.svelte:559-606`**（注意大文件预算 1769/1769，先将播放循环控制器抽进 `desktop/renderer/src/lib/reviewPlaybackLoop.ts`）：
   - 删除「挂载即永久 60fps `requestAnimationFrame(tick)`」；
   - 改为事件驱动按需启停：
     - 监听 `video` 的 `play`、`playing`、`pause`、`ended`、`seeked`、`loadedmetadata` 事件，以及 `scrub.active` 与页面 `visibilitychange`；
     - **仅当 `!video.paused && !video.ended && !document.hidden` 或 `scrub.active` 时才调度下一帧 `rAF`**；
     - 暂停、切到非核对台视图或窗口隐藏时，`rAF` 彻底停转（0fps）。
3. **释放非活跃 `<video>` 解码器与切换影片清理**：
   - `ExportMonitor.svelte`：当当前视图不是 `export`（通过 prop `active={app.view === 'export'}` 传入）时，暂停视频并在延迟 15 秒未切回后清空 `videoEl.removeAttribute('src'); videoEl.load();`（切回 `export` 时自动重新挂回 `videoSrc`），避免后台同时常驻两套 1080p/4K 硬件解码器；
   - 切换影片（`openMedia`）时：显式清理上一段媒体的 `ttsAudio` 播放、`audioRescue` 的临时 `Audio` 节点、`reviewViewport` 旧峰值缓存。

#### 任务 2.3：设置页「内存与模型状态」可见可释放（轻 UI，遵循 `DESIGN.md`）
- 在 `desktop/renderer/src/components/settings/env/HardwareMetrics.svelte`（设置 → 运行环境 → 本机总览）增加一行简洁状态（完全复用现有 `InsetRow` / `MacButton` 原语，不违背红线 #7 主题令牌）：
  - 显示当前内核常驻内存（sidecar RSS）与已加载模型徽章（如 `Whisper · 已载入` / `LM Studio · 已载入` / `当前无常驻模型`）；
  - 提供「释放模型内存」按钮，调用 `POST /api/system/release-memory` 并刷新显示释放前后对比。

#### Phase 2 验收标准（必跑必绿）
1. `cd desktop && npm run check && npm run check:svelte && npm run build && npm run test:main` 全部 0 错误。
2. 新增前端/主进程单测：`desktop/test/log-throttle.test.cjs`、`desktop/test/review-playback-loop.test.mjs`。
3. 无窗口截图验证（`bash tools/dev/shot.sh` + `KIKUSUB_DEV_EVAL` 检查 `window.__lastError` 为 `null`、`ExportView` / `ReviewView` / `SettingsView` 切换零 `effect_update_depth_exceeded`）。
4. 全量门禁：`bash tools/check/tier.sh l2` 全绿。

---


### Phase 3（P3 · 后续长期架构预案，⚠️ 本轮未经用户确认暂不施工）

> **说明**：完成 Phase 0–2 后，90%+ 的实际内存不释放问题（16 GB LM Studio、⌘Q 孤儿/假死、6 个模型释放漏口、3.8 GB Demucs 峰值、170% CPU 前端死循环）均已根治。
> 但受限于 CPython `pymalloc` 碎片与 Apple Silicon PyTorch MPS 底层 Metal shader / allocator 池的原生特性，单进程 Python sidecar 在跑完一次大模型推理并全部 `unload()` 后，进程 RSS 仍可能比冷启动高出 **400 MB – 1.5 GB**（直到进程退出才由 OS 100% 回收）。

若用户后续希望做到「**跑完转写空闲 3 分钟后，物理内存几乎 100% 归零到 < 80 MB**」，可启动 Phase 3：
- **推理子进程隔离架构（Worker Subprocess Isolation）**：
  - 主 `sidecar` 永不 `import torch` / `transformers` / `demucs` / `sherpa_onnx` / `omnivoice`，始终保持 ~60–80 MB 纯 API 网关；
  - 将重型推理封装为独立短命子进程 `kikusub-worker`（通过本地 Unix socket / stdin-stdout JSON-RPC 通信）；
  - 空闲超过 180 秒或用户点「释放内存」时，直接终止 `kikusub-worker` 进程——由 macOS 内核 **100% 物理回收全部 Python 堆、ONNX Arena、PyTorch MPS 池与 Metal 缓存**；
  - 代价是需同步改造 PyInstaller 打包脚本（`tools/pack/build_sidecar.sh`）与跨进程进度/取消转发，工程量较大，建议在 Phase 0–2 实测验证后再决定是否立项。

---

## 5. 给 DeepSeek 的执行顺序与自检清单

执行时严格按以下顺序推进，**每一步验收绿了再进入下一步**：

1. **建立基线**：
   - `git status` 确认干净 → `git checkout -b fix/memory-lifecycle-and-release`
   - 跑 `bash tools/check/tier.sh l0` 确认基线绿灯
2. **实施 Phase 0（退出链路 + LM Studio 卸载）**：
   - 抽 `desktop/main/sidecarLifecycle.cjs` & `desktop/main/quitCoordinator.cjs` 并在 `main.cjs` 接线
   - 补 `core/ai_local_model.py::unload` + `core/local_model_idle.py` + `server/routes_memory.py` + `uvicorn timeout_graceful_shutdown` + `LocalModelPanel.svelte` 卸载按钮
   - 补单测并跑绿 Phase 0 验收
   - 分层提交：`fix(core,server): 本地 LM Studio 模型卸载与优雅关机收敛`、`fix(desktop): 修复 ⌘Q 退出顺序/假死兜底/孤儿进程回收`
3. **实施 Phase 1（Python 内核全部模型释放缺口 + 峰值削减）**：
   - 新建 `core/mem_cleanup.py`
   - 依次修 Sherpa / FireRedPunc / VAD（去重+释放）/ CtcAlignLayer / Demucs（栈帧+流式写盘）/ 各引擎统一 `release_accelerator_memory()`
   - 改 `_warmup` 为按需懒加载 + VAD 后释放冗余音频数组 + 裁剪历史 Job 大对象 + `_PEAK_CACHE` LRU
   - 补单测并跑绿 Phase 1 验收
   - 提交：`fix(core,server): 补齐全部模型卸载链路与 Demucs 流式写盘，消除长片峰值与冷启动 torch 常驻`
4. **实施 Phase 2（渲染层死循环 + 空转 + 内存面板）**：
   - 无窗口复现并根治 `effect_update_depth_exceeded` + 双端日志熔断
   - 修复 `backgroundThrottling: !SHOT_PATH` + 暂停/后台停止 `rAF` + 导出页非活跃 `<video>` 释放
   - 接入设置页「本机总览」内存状态与「释放模型内存」按钮
   - 补单测 + 无窗口截图验证 + 跑 `bash tools/check/tier.sh l2` 全绿
   - 提交：`fix(desktop): 根治 Svelte 异常循环与后台 rAF 空转，增加内存状态与一键释放入口`
5. **最终检查（严禁跳过）**：
   - `python -m pytest tests/test_big_file_budget.py`（确认 15 个大文件全部 `<= BUDGET`，缩减超 100 行的已同步下调 `BUDGET`）
   - `python -m pytest tests/test_core_boundary.py tests/test_import_graph.py tests/test_no_bare_binaries.py tests/test_no_window_policy.py`
   - `cd desktop && npm run check && npm run check:svelte && npm run build && npm run test:main`
   - 同步更新 `docs/contracts/desktop-lifecycle.md`（记录新的退出序列：flush → unload local llm → stopSidecarAndWait → delete，以及 1.5s ACK 兜底与双击 `⌘Q` 规则）与本文件状态。
   - **打包提醒**：若需验收打包版 `.app`，执行 `bash tools/pack/rebuild.sh`（**严禁加 `--open`**），交由用户本人手动双击验证真实 `⌘Q` 内存回落效果。
