# 待办（唯一入口）

> **本项目所有"还没做的事"只写在这里。** 不要在会话里口头答应、也不要只写进某次 sprint 记录——
> 下一个会话读不到的东西等于不存在。方法论那篇（`docs/contracts/engineering-practice.md` §5）
> 只留三条与方法论直接相关的说明，具体条目以本文件为准。

## 怎么用

1. **新增**：发现的问题、想做的功能，写进对应优先级，一行一条；
2. **必须写验收**：没有验收标准的条目做完也无法判断完成，等于没做；
3. **完成**：移到最下面「已完成」，写 commit hash 和一句结果，**不要直接删**；
4. **优先级**：`P0` 会咬人（数据/发版/用户能用）→ `P1` 结构缺口（现在不做以后更贵）→ `P2` 存量债（能做则做）。
5. 改这张表本身**不需要**跑全量测试，跑 `pytest -q tests/test_docs_health.py` 就够。

---

## P0：会咬人（用户已经在报）

| # | 项 | 出处 / 为什么 | 验收 |
| --- | --- | --- | --- |
| 8 | **2026-12-13 跨会话问题清单（Q1–Q4；Q1 的 S1–S3 已落地）**：专名词表 v2 全链路重构、个人词库修复/衍生词块与风格校准库全链路激活、播放卡顿断音与 ⌘Tab 切窗复读根治。详见 [2026-12-13-跨会话问题调研与待执行清单.md](archive/2026-12-13-跨会话问题调研与待执行清单.md) | 2026-12-13 跨会话集中调研收口，待统一分阶段执行 | 清单内各阶段门禁通过且 `tier.sh l2` 全绿 |

## P1：结构缺口

> 编号**不做重排**：`P1-5` 这类编号被 `contracts/in-progress.md` 与归档标定文档按号引用，
> 挪一次就全断。已完成的条目直接从表里摘掉、下面「已完成」补一条，号位留空。
> 当前空号：**2**（svelte-check 清零并进 CI）、**4**（契约数字与代码对账）。

| # | 项 | 出处 / 为什么 | 验收 |
| --- | --- | --- | --- |
| 1 | **环境钉版本**：加 `.python-version`（3.12）与 `desktop/package.json` 的 `engines.node`；把"venv 在工作区根 `../.venv`"写进 CONTRIBUTING | 审计 P1-3：本机 `python3` 是 3.14、CI 是 3.12，已经分叉（`server/__pycache__` 有 cpython-314 产物） | 新 clone 后按文档操作，`python3 -m pytest` 不会用到错解释器；CI 与本地版本一致 |
| 3 | **`popIn` 未定义**（`QaPanel.svelte:398`）：`in:popIn` 指向不存在的函数，编译后是全局查找，质检浮窗的进场动画是死的 | 2026-11-13 接入 svelte-check 时发现；用户确认"先不用修" | 选定一种动画（缩放/淡入/去掉指令）并手点验证浮窗开合 |
| 5 | **Anime Whisper 逐字对齐**：已做通用对齐层（`core/align_layer.py`，借 Qwen 的 acoustic-only CTC 头 + 人工文本）。实测单句段起点 p90 320ms / 终点 p90 477ms（去掉人工提前/停留的系统性偏移后），比原来的字符比例分配（p90 1.35s）好 4 倍，但**仍未达到 ±150ms**，所以只作为可选层 `whisper.use_ctc_alignment`（默认关，多常驻一份 Qwen 权重 5.1GB）；300s 窗口实测 CER 5.96% → 5.30%、起点 p90 0.934s → 0.745s、字幕时长中位 3.48s → 2.13s（人工 2.46s）| 2026-11 两片实测：9 个句首缺字样本扩窗直送全部恢复；两引擎错误互补；`mean_logprob` 已算但未接质检 | 对齐层默认开启后，同一素材起点 p90 进 ±150ms 且不劣化 CER；在此之前保持默认关 |
| 6 | **日语引擎优化路线**：[docs/日语引擎优化路线-2026-11.md](日语引擎优化路线-2026-11.md)。**P0-2 评测台已入库**（`tools/eval/`：`run_clip.py` / `ab_onset.py` / `probe_window.py` / `baseline.json`）→ **P0-1 已完成：qwen 句首提前默认 400 ms**（Test 二 CER 13.42%→11.47%、句首缺字 5→1；whisper 实测 CER +1.61pt，**不启用**，记为负结果）→ P0-3a 已诊断（AUC <0.75，不上线）→ **P1-1 段一/段二已完成**（`kind="compare"` 只回文本；核对台「当前条目」与质检条目可发起复核），段三（多选批量）已完成；P1 = 第二引擎按需复核 / ForcedAligner spike / 专名词表 | 2026-11 两片实测：9 个句首缺字样本扩窗直送全部恢复；两引擎错误互补；`mean_logprob` 已算但未接质检 | 按文档 §4 各项验收；S1 结束先交 A/B scorecard，再决定后续。**注意**：评测数字只在同一解释器内可比（`.venv` 与 anaconda 的 silero-vad 5.1/6.2 不同，同片 CER 可差 2pt），卡片已记 `env` 指纹 |

| 9 | **Q1-S4 Qwen3-ASR 源头热词偏置 + A/B 实测门禁**：`core/qwen_ctc.py` 支持 `glossary_prompt` 传入 `apply_transcription_request(..., prompt=...)`，pipeline 与 `routes_jobs.py` 透传系列/单片词表，`TranscribeView` 展示生效热词胶囊 | 2026-12-13 跨会话清单 Q1 剩余项（已归档，摘要见 T3 记录） | 在 `TRACK1` / `TRACK3` 上跑无窗口 A/B，记录人名命中率与 CER 变化、无复读幻觉回归后默认开启 |
| 10 | **Q1-S5 超省 token AI 稀疏巡检 + 自动抽取词表沉淀**：`core/glossary_ai_scan*.py`（待建）（稀疏 JSON 协议 + 复用 `lexicon_autofill.resolve_target` 的 `sensitive` 本机回环硬门禁），`TranslateView` 提案卡「一键存入专名词表」 | 2026-12-13 跨会话清单 Q1 剩余项 | `tests/test_glossary_ai_scan*.py`（待建）：sensitive 拒绝远端 URL（先拒不发包）、非法下标丢弃、端到端并入巡检队列 |
| 11 | **雨声/环境降噪复测**：`core/denoise*.py`（待建） / `M_denoise` 急救轨 / `preprocess="denoise"` 三处产品接入**本轮不做**（Phase 5A 实测 DPDFNet/GTCRN 在远距人声 vs 宽带雨噪上会同时压人声，未达标）。保留 `tools/eval/denoise_ab.py` 与 `models/denoise/` 作为复测台 | 2026-12-14 画面文字/雨声清单 T5（已归档） | 换模型（如 `OfflineSpeechDenoiserVoxLockModelConfig`）或用 `gtcrn` 只驱动 VAD（`vad_only`）时重跑同段评测；清晰对白不退化且找回 `04:22–04:34` 漏句再谈接入 |

## P2：存量债（能做则做）

| # | 项 | 出处 | 验收 |
| --- | --- | --- | --- |
| 1 | 布局语义块合并：`.actions` 6 份、`.empty` 6 份、`.sec-head` 3 份、`.sec` 3 份 | `desktop/test/style-baseline.json` | 每合并一处就把基线数字调小，最终到 1。**⏸ 暂缓（2026-11-13）：动正在跑的界面，需单独一轮 + 截图 PSNR + 手点** |
| 2 | 主题色裸值 → 令牌：`ExportView.svelte:1029` `#8fa6ff`、`:1281` `#14161c`，以及 `themes.ts` 的 swatch 与 `app.css` 双写 | 审计 P2-3 | `style-drift.test.cjs` 增加"组件内不得出现 hex"规则并绿。**⏸ 暂缓（2026-11-13）：同上** |
| 3 | 大文件预算：**15 个**（阶段 D 的 G3 从 2 个扩来）——`core/` 最大的 6 个（`video_export` 3568 / `transcribe` 2289 / `ai_local_batch` 2177 / `qwen_ctc` 1786 / `agent_diag` 1227 / `lexicon` 1078）、`server/` 最大的 4 个（`routes_ai` 3227 / `jobs` 2471 / `sessions` 2121 / `routes_cues` 1510）、`main.cjs` 1769、`lib/api.ts` 3411、`kikusub.py` 5788，加原有 `store.svelte.ts` 2988 与 `ReviewView.svelte` 1769 | `tests/test_big_file_budget.py`（BUDGET 是唯一数字来源）、engineering-practice §5 | **不做一次性大重构**。改成“随功能抽”：预算只许下调；新增功能前先把本次要用的纯逻辑抽出去（前端 → `lib/`，Python → 同层纯函数模块，CLI → 按命令族）。`views/` 与 `components/` 的另外 15 个千行文件**刻意不冻结**（界面迭代频繁，硬冻结会让人天天改预算） |
| 4 | 机械化测试清理：81 个单断言用例抽检过，多数合理 | 审计 P2-… | 扫一遍删掉"删了没人疼"的用例 |
| 5 | **中文术语表 / ITN 后处理**：FireRed 把 eSIM 写成 `E SIM`、`10月3号` 写成 `十月三号`；SenseVoice 把 eSIM 听成「一信」。这是词表问题，不是参数问题（[标定文档](archive/转录标定-中文-2026-11.md) §2） | 2026-11-14 中文引擎标定：剩余错误集中在专名与数字写法 | 用户可编辑的热词表（术语 → 规范写法）生效后，同一素材的 CER 再降 ≥1pt，且不影响未被映射的句子；与日语侧 P1-3 词表共用一套界面 |
| 6 | **润色页分段与断句重排统一到同一套 `reshapePlan` 模型**（2026-11-15 顺查结论：**不是**同一类 bug，但同一机制） | 断句重排修复时的顺查 | 润色页**没有**「组件重建清空进度」问题：`resetAi()` 全仓库没有调用点，`ai.segments` / `ai.filled` / `ai.pasteText` 都在模块级 `$state`；`planAiSegments()` 每次 `cuesRevision` 变化都重算，但润色是 1:1 车道（`apply_polish()` 逐条保条数与时间轴），重算结果逐段相同，所以安全。**残留盲区**：在核对台做结构编辑（删 / 并 / 插）后回来，分段会变成另一套，`ai.filled` 的旧 key 变孤儿 →「已回填 x/y」静默归零；此时按旧段号粘回的稿子会被 422 拦下（条数校验），**不会**错位覆盖。要做的是：段身份换成原稿起条号 + 已开工不静默重切 + 失效横幅，与断句重排共用一个模块 |
| 7 | **`ReportView.svelte:147` 仍按正文匹配状态**：`report.raw_text.includes('转录已中途打断')` 靠报告里的中文字符串判断，改一个字横幅就消失 | 阶段 C-1 审计（S3 只把 API 错误改成按 `code` 映射，报告正文这条没动） | 由后端在报告里给一个布尔/枚举（如 `report.interrupted`），前端不再 `includes` 中文 |
| 8 | **`routes_lexicon.py:352` 的 `detail` 是 dict**：`{"code","message"}`，而前端 `api.ts` 的错误解析只认 `typeof === 'string'`，用户看到的会是 `[object Object]` | 阶段 C-1 审计（408 处 `HTTPException` 里只有 2 处是 dict） | 改成 `raise ApiError(...)`（走 S2 的骨架），或前端加 dict 分支；两处统一形态 |
| 9 | **模型探测误报**：`main.cjs:543` `modelsPresent()` 与 `:633` `findTool()` 的 `catch` 把权限错误当"未安装"，首启向导会建议重新下载已有模型 | 阶段 C-1 审计（两处空 `catch` 未在 S1 改写：不在请求关键路径上） | 权限错误单独上报（`EACCES` 走"无权限"文案而非"未安装"），并记一条 `log.warn` |
| 10 | **S7 导出状态机（阶段 D 未做）**：`store.exporter` 的 `running` / `planLoading` / `stylesLoaded` / `optionsLoaded` 等零散布尔仍是四个独立字段，理论上存在 `running && planLoading` 这种非法组合 | 阶段 D-1 §3.2 排期第 8 项，D-1 §7.2 标为「按需」 | 引入 `ExportPhase` 联合（idle/planning/ready/running/done/failed/cancel），旧字段降为 `$derived`，视图零改动；先补 8 条迁移单测，再跑导出页无窗口截图比对。**为什么本轮没做**：`lib/exportProgress.ts` 已有 11 条单测锁住事件映射，真要改成状态机得重写整条进度链，而验证它必须真跑一次成片导出（ffmpeg + 真实片源），收益/风险比不如先做阶段 E |
| 11 | **深度包 D1–D6（阶段 D 刻意未做）**：D1 `ai_local_batch` 5 runner 抽公共批循环 / D2 拆 `routes_ai.py` / D3 拆 `video_export.py` / D4 `sessions.py` 域对象化 / D5 拆 `kikusub.py` / D6 逐路由补 `response_model` | 阶段 D-1 §3.3，D-1 §7.1 拍板「本轮暂缓」 | 每个包单独窗口期、单独 commit；D1 需要 15 组输出快照，D6 按域分批每批 ≤10 端点（生成管线 G4 已就绪） |

---

## 明确不做（不是待办，别反复提）

| 项 | 为什么不做 |
| --- | --- |
| 本地 CHANGELOG | Release notes 是唯一对外日志，两处写同一个事实必然漂移（`docs/release.md`） |
| 云端更新配置 + 秒级回滚 | 本项目 DMG 手动分发、没有 autoUpdater；回滚口径见 `docs/release.md` §6 |
| 多模型互相 review | 固定单一模型开发；替代方案是 `docs/review.md` 的自审清单 + 三个补偿动作 |
| 手工整理仓库 md 表格对齐、去 Obsidian frontmatter | 笔记工具会重新写回；已接受为约定，巡检反而可以用 `updated` 判断文档年龄 |

---

## 已完成

| 日期 | 项 | 提交 |
| --- | --- | --- |
| 2026-12-13 | **Q1-S1–S3（专名词表 v2）**：实体卡模型 + 三条通道分轨投影 + series/media 双作用域 + 纯本地 0-token 发现/巡检 + 非模态右侧抽屉（打开时主舞台让宽，绝不遮挡画面）。`TRACK1` 212 条实测：发现 5 条（2.4%）命中双主角、巡检 16 条（7.5%）并召回用户人工漏掉的 `#058`。详见清单 [§Q1.4.5](archive/2026-12-13-跨会话问题调研与待执行清单.md) | 见 `git log` |
| 2026-12-12 | **2026-12-12 两批现场问题（C1–C6 + A1–A6）**：章节覆盖率随字幕刷新、音频/封面图导入与监看重设计、三层存储治理、试听落地回调与切页幂等暂停。归档记录：[2026-12-12-四项现场问题-调研与执行清单.md](archive/2026-12-12-四项现场问题-调研与执行清单.md) · [2026-12-12-试听与播放状态-四项现场问题-调研与执行清单.md](archive/2026-12-12-试听与播放状态-四项现场问题-调研与执行清单.md)（播放遗留卡顿与 ⌘Tab 复读已收口至 P0 #8 §Q3） | `c5d5c57..942290a` `0f3146f..fb5633a` |
| 2026-12-11 | **P1-2（svelte-check 清零并进 CI）**：存量类型错误 9 → 0（`global.d.ts` 补 `*.png` 声明、`QaPanel` 补 `popIn`、`TranscriptState` 补回调包装、ReviewStage/ReviewView 对齐 Svelte 5 `@attach` 清理函数签名），基线冻结在 `desktop/test/svelte-check-baseline.json`（`errors: 0` / `warnings: 30`），CI 的 desktop job 已加 `npm run check:svelte` 一步。验收达成：`npm run check:svelte` 报 0 错且是 CI 的一步 | `163a9e2`（清零）/ `0ac6586`（进 CI） |
| 2026-12-11 | **P1-4（契约里的数字 vs 代码）**：`tests/test_docs_health.py` 此前只查链接/路径/体积，**不读任何数字**，于是 `review-console.md` 的「≤50 步」谁也没在看。新增 `test_contract_history_limit_matches_code`：从 `server/sessions.py` 读 `HISTORY_LIMIT` 真值，再去契约里断言「≤N 步」与「**N 步统一工作区历史**」两处同时出现——方向是"文档别写过期的数"，不是反过来拿文档驱动代码。已验证：把常量改成 42 该用例立刻红，回滚后重新绿。注意 `desktop/test/reviewConstants.test.mjs` 的注释此前把文档侧推给这个文件，而这里并没有对应断言，两头都以为对方在看 | 见 `git log` |
| 2026-12-11 | **阶段 D：模块边界、单一来源与安全重构（D-2a / D-2b / D-3 一~三 + 3 笔 C 类）**：**护栏** ① `tier.sh` 的 ruff 跟随解析出的解释器（干净 shell 不再 command not found）；② G1 `tests/test_import_graph.py`（P1–P7：core 全量 98 模块可导入、不泄漏 UI 依赖、服务层不反向 import 路由、路由间不借私有符号、CLI 纯 HTTP、无模块级取消事件、模块级无环）；③ G2 `desktop/test/layering.test.mjs`（T1–T6：lib 不 import views、组件不 import 视图、纯 ts 不读 runes、lib 无静态环、视图不直写 exporter、lib 只有 store/setter 模块能写 exporter）；④ G3 大文件预算 2 → 15 个（core 6 / server 4 / main / api.ts / CLI）；⑤ G4 `tools/gen/openapi.py` + `ts_types.py` → `api.gen.ts`（110 个请求模型）+ 漂移守卫，`/api/params` 与 `/api/chapters` 补 `response_model`。**结构** ⑥ S1 `core/sidecar.py` 收口 7 份媒体指纹与边车路径（先写 12 条 parity 测试锁死逐字符路径，含空串三档语义）；⑦ S2 `server/payloads.py` 消掉 16 处跨路由私有 import；⑧ S3 `is_qa_detached` 下沉，P3 白名单清零；⑨ S5 人声分离默认值上移 store（整片 + 选区两条链），`api.ts` 变纯传输；⑩ S4 导出页 5 处直写收口到 `lib/exportDefaults.svelte.ts`（**绝不进历史**）；⑪ S8 `clip_cases.json` 双端契约夹具（42 + 37 条，抓出并修掉 `safe_label` 的 `+` 折叠漂移）；⑫ S9 解开 store ↔ cueInsert / trackRemoval 两个环（lib 环清零）；⑬ S10 本机存储/偏好/日志搬进 `prefs.cjs`（main.cjs 1963 → 1769）。**C 类 fix** ⑭ `proxy.py` 流式压制补 SPAWN_LOCK + 退出守护（防孤儿 ffmpeg）；⑮ AI 分块参数空输入回退后端默认、显式 0 不再被吞；⑮ `_output_dir` 收口成唯一实现，缺配置 500 而非写到进程 CWD。门禁：L0 9 项 5.1s、L2 全量 **2165 passed / 1 skipped（36.6s）**、`test:main` 842 条、core 域 1185 条、server 域 846 条全绿；preflight 只剩两条发版项（分支未合 main / sidecar 需重打）。手册：`KikuSub-工程治理分阶段提示词.md` 阶段 d 已打钩；剩余 S7 与深度包见 P2-10/11 | `b7eaaf9` `1ca9c9c` `5877c26` `7f4ba9c` `749e601` `31c1e59` `be7162c` `56fe2f5` `d48a01a` `94a7a46` `9673254` `1cdd336` `2544183` `ad654b5` `06f297d` `9d9e189` `ed5a97c` `db1453b` `75f0e15` `aabd96e` `e95cb19`（共 21 个 commit） |
| 2026-12-11 | **阶段 C-2：四项可观测能力落地（S1–S4）**：① **统一 stage 打点**（`core/obs.py`，纯标准库）——`@contextmanager stage(name, **fields)` 记 `stage/duration_ms/ok/error_code`，失败记 `ok=false` 后原样 raise；14 处关键节点（`transcribe.asr` / `export.encode` / `media.open` / `app.quit.flush` / `workspace.flush` 等），并顺手修掉 18 处关键路径静默吞错（130 处 pass-only 里 85 处是良性兜底，不清零、改用基线守卫保证零新增）。② **32 个稳定错误码**（`server/errors.py`）——`detail` 永远是字符串（旧客户端/CLI 只认它），新增 `code/message/hint/retryable/request_id/details`；`AiError` 加机器可读 `kind`，`from_ai_error()` 映射且保持改造前的 403/429/502；500 手动补 `X-Request-Id`（`ServerErrorMiddleware` 在外层）。③ **前端按码映射文案**（`lib/errorText.ts`，32 码 + `NETWORK`/`UNKNOWN`）——删掉 `message.includes('409')` 这类文本匹配，`test_error_codes.py` 校验后端每个码前端都有文案。④ **一键诊断包**（`core/diag_bundle.py` + 3 端点 + `kikusub diag bundle`）——七层目录、8MB 硬上限、日志按头部截断、`manifest.json` 带每成员 sha256；脱敏三道闸（白名单构造 fail-closed / 值级正则 / 路径），日志也过一遍；`sensitive` 模式把媒体名换成 `<media:sha1前8位>` 并把原 stem 当 mask 抹进日志。实测真机导出 13 个成员 / 40KB / 2429 处路径脱敏 / 包内无 `sk-`·`Bearer`·`/Users/sws`。契约：`contracts/desktop-lifecycle.md` §3.5「诊断包」。回归：`tests/test_obs_stage.py`(7)、`tests/test_server_errors.py`(7)、`tests/test_error_codes.py`(3)、`tests/test_diag_bundle.py`(12)、`desktop/test/error-text.test.mjs`(7) | `966553f` `7c842c2` `adfb20e` `e1701c8` `0cf6393` `b93ddfe` `4446537` |
| 2026-12-11 | **空字幕占位条不再被区间写回删掉（P1，顺查于核对台修正）**：用户点「添加空字幕」得到的空条还没打字，而 `core/cues.py::_unique_sorted_cues()` 过滤空文本、`merge_replace_range()` 又拿它收尾——急救采纳 / 转写选区 / 追加转写都会把它静默删掉。修法：`_unique_sorted_cues(..., keep_empty=)` 加开关（默认仍丢弃，模型侧空结果不是字幕），旧表这一侧保留占位条、新句这一侧的空文本仍丢；占位条落在被替换区间内时随区间换掉。同一类「会话表往返」也顺手修了 `core/qa.py`（4 处）与 `core/audit.py`。契约：`contracts/review-console.md` §3.4「添加空字幕」与 §3.4.20。回归：`tests/test_server_jobs_range.py`（4 条：区间外保留 / 区间内替换 / 新句空文本仍丢 / 会话级写回含译文轨不错位）、`tools/shots/verify_bilingual_insert_and_adopt.mjs` 去掉「先打字」绕行 | `见 git log` |
| 2026-12-11 | **核对台三处交互修正（P0）**：① 倍速从写死的四档 `0.5/1/1.5/2` 改成**无极 0.25×–4×**（`lib/playbackRate.ts` 对数刻度滑杆，`1×` 恰在正中、`2×` 在 75%），走带条时间码右侧**常驻**倍速胶囊（1× 时也在——原来非 1× 才出现，这正是「不知道能调」的原因），浮层里九档预设 + 键位提示，新增 `⇧1/⇧3` 粗调 ±0.5；②③ 添加空字幕 / 右键添加字幕**不再把显示模式踢回原文**（`insertCueAt()` 里那句无条件 `setTrackMode('source')` 会把该片 `mediaTrackPrefs` 写死成原文，下次打开还是原文）；急救**采纳后补 `loadTranslations()`**（服务端 `remap_track()` 重排译文而回包不含译文，旧实现让双语列整体错位一条）；④ AI 补译**直接落轨**，删掉「AI 草稿 · 未保存 / 采纳」中间态（一步历史、`⌘Z` 可退）。契约：`contracts/review-console.md` §3.4 / §3.4.6 / §3.4.20。回归：`desktop/test/playbackRate.test.mjs`（9 条）、`tools/shots/verify_review_transport.mjs`（42 条，其中 17 条倍速）、新增 `tools/shots/verify_bilingual_insert_and_adopt.mjs`（27 条）、`tools/shots/verify_translation_flow.mjs`（27 条，顺手修好两处早已失效的选择器）。实施记录：`sprints/2026-12-review-console-fixes/plan.md` §9 | `bfdd247` `39c58bd` `ec34ad3` `b8fd306` |
| 2026-12-10 | **导出界面前后端重构（Phase 0–5）**：波形连续指数缩放 + 视窗动态高清采样 + 可点选章节色条 + 波形直接拖选（4px 阈值，与核对台同手感）；多选章节默认合并成 1 个成片、可切按章拆分（后端相邻归并 / 跨章逐段编码后无损 concat / 字幕与章节按累计偏移重排）；监看区去掉「成片监看 / 互动画面 / 字幕精渲 / 字体特写」，全模式实时叠字且硬字幕/ASS 1:1 保真（`lib/exportStyleRender.ts` 与后端 `style_metrics()` 同公式，有对账单测）；右栏收成「导出成片 \| 导出字幕」2 页签，字幕样式仅在 burn/ASS 时内联，画幅/编码/色彩/性能折叠成带摘要的高级区，输出目录固定底部 Dock；后端同尺寸不再强插 `scale=lanczos`、macOS soft 走 `videotoolbox_vld` 零拷贝、`-allow_sw 0` 杜绝静默软回退、VT 按档位 `-prio_speed`/`-power_efficient`、`-threads` 只用于滤镜（实测钉死帧线程会慢一倍）、硬字幕改单路 `ffconcat` 透明字幕流 + 1 次 overlay、AAC 源音频直通、进度带指数平滑 ETA；估算模型换成实测基准表。修复：`chapters.svelte.ts` 把多段选择改写成单章导致多选失效、`setExportClip` 后计划不刷新、范围弹层被舞台裁切且深底深字。实测（1080p 60s）：soft hevc 6.93/6.92/11.45×、soft h264 5.87/7.43/14.95×、burn h264 7.27/6.54/13.30×、burn hevc 6.91/7.00/11.45×，max/quiet 1.66–2.55×。契约：`contracts/export-and-prompt.md` §3.8.2、`docs/export-benchmark-2026-12.md`。回归：`tests/test_export_segments.py`（7 例）、`desktop/test/{exportSegments,exportStyleRender,exportStorage}.test.mjs`（28 例）、`tools/shots/verify_export_layout.mjs`、`tools/shots/verify_export_interactions.mjs`（19 项） | 见 `git log` |
| 2026-12-10 | **K-3（P2）收口 + R-1/R-2 回归修复 + P3 签收**：修复 `AiPolishPage` 双模式显隐反转、`BatchParamsPopover` 默认开启「管理模板」及设置页 `AiTab` 补「管理提示词模板」入口；P3 四色板 OKLCH 校验与无窗口截图签收；删除死组件 `AiBatchToolbar.svelte`；`PolishView` / `TranslateView` 接入 `StatusStrip` 单槽告警（独立保留 `align-other` 详情项）；补译并入翻译页范围选项，移除 `GapFillCard` 顶部横幅仅保留 `ModalSheet`，`/api/ai/jobs` 补齐 `indices` 补译通道（不覆写整轨提案）；`ReshapeView` `ops` 降级二级菜单并迁入底部 `AiApplyBar`；三页动词、分段胶囊轨（修复 `SegmentPlannerBar` `doneIndexes=[]` 误判与 `aiWorkspace` 区间同步）与 Keep-Alive `app.view` 门控对齐。契约：`contracts/ai-proposal.md` §3.7.12/§3.7.14。 | 见 `git log` |
| 2026-12-10 | **K-3（P2，部分完成）+ K-4（P3）+ P4 本轮范围**：AI 润色合并为单页双模式（`AiPolishPage`，⌘5/⌘6 兼容）；重排页接时间锚定分段（`reshapePlanBridge`）并把 5 条堆叠告警收敛成 `StatusStrip` 单槽；核心视图按 `visitedViews` Keep-Alive（切页只切 `display:none`，离开核对台暂停播放）；22 处 `window.confirm` 改为异步 `confirmSheet()`（独立宿主 + 复用 `ModalSheet`，全仓清零有守卫）；导入页接「上次工程离线」卡片；四套色板收敛为共享 OKLCH 色阶（每板只写 `--hue`），旧 `--text*` 全仓退场（剩余 P2 收尾已于同日下一条完成）。契约：`ai-proposal.md` §3.7.12/§3.7.1、`review-console.md` Keep-Alive 与确认框口径。 | 见 `git log` |
| 2026-12-10 | **K-2（P1）外部 API 可秒断 + 发起前确认 + 时间锚定分段**：`core/ai_client._post_cancelable()` 用 `http.client` + 100ms 取消轮询，取消时 `shutdown(SHUT_RDWR)` 直接断 socket（实测 <100ms，旧实现最坏 120s）；取消**不销毁已完成的分块**（`AiPolishCancelled.partial` → 部分提案，未完成条目标「未完成（已停止）」）；付费 API 发起前统一确认（`components/ai/AiConfirmSheet.svelte`，只问范围/条数、模型、批数，本机 loopback 可勾「本会话不再提示」）；生成态按钮改「停止 / 正在中断…」并置灰。分段改为 `lib/segmentPlan.ts` 的**时间锚定**计划：开关即生效（不再敲回车），计划建立后冻结、条数变化只重新投影，重排前段不再让后段漂移。契约：`contracts/ai-proposal.md`（取消语义）、`前端界面优化执行清单` A3 已回改为指向本项。回归：`tests/test_ai_cancel.py`、`desktop/test/segmentPlan.test.mjs`、`tools/shots/verify_segment_plan.mjs` | 见 `git log` |
| 2026-12-10 | **K-1（P0）持久化主权收归服务端 + 无损工作区快照 + 退出两阶段 Flush**：单文件 `{stem}.{media_cache_key}.workspace.json`（原子写 + `.bak`）取代 `.autosave_draft.srt + .i18n.json` 的有损往返；`Session.bump()` 后自动防抖落盘，GUI / CLI / Agent / 本地批处理一视同仁；`before-quit` 先 `POST /api/session/flush`（硬超时 1.5s）再停 sidecar，lifespan shutdown 里再兜底刷两次；旧格式按 cue id / base / 时间容差对齐恢复并在响应里如实报告 `aligned` / `dropped`；快照按媒体指纹分段，同名不同片不再互相覆盖。契约：`contracts/review-console.md`「核对期保存」、`contracts/desktop-lifecycle.md`「退出前清理」。回归：`tests/test_workspace_persistence.py`（12 例）、`tools/shots/verify_workspace_flush.mjs`（真机两程：写完立刻 Flush + 重启恢复含空行字幕的译文） | 见 `git log` |
| 2026-12-09 | **按选区添加字幕**：框选一段时间后右键「添加字幕」，字幕条起止就是选区两端（旧版永远在光标处插 0.8 秒，用户还得手动拉回对齐）；没有选区时才回到 0.8 秒。落点判定 `lib/cueInsertPlan.ts`（12 条单测），动作层 `lib/cueInsert.svelte.ts`，store 只再导出。契约：`contracts/review-console.md` §3.4；回归：`tools/shots/verify_cue_add_and_flag_return.mjs` A 段 | 见 `git log` |
| 2026-12-09 | **疑难筛选进出后回到原句**：进「只看疑难句」再退出会跳回第 1 条；且退出后在波形上点同一条字幕，底部表格不跟（要先点旁边一条再点回来）。根因是行号投影换血后没人重新定位、`lastRevealed` 去重锚点吞掉了滚动。修法：`refocusAfterFlagFilter()` + `scrollRowFor()` + 筛选态不改选中行。契约：`contracts/review-console.md` §3.4.5；回归：`desktop/test/reviewFlagScroll.test.mjs`、`verify_cue_add_and_flag_return.mjs` B 段 | 见 `git log` |
| 2026-11-20 | **WhisperJAV 借鉴周期（P0–P3）收官**：Anime Whisper 句首静音拉回（`whisper.enable_start_repair` 默认开，关闭 = 旧时间轴逐字节一致）、纯发声进质检（`nonverbal`）、WhisperSeg 设为默认 VAD（Test 二 CER 15.48%→10.67%、>4.3s 超长条 6→0、质检 76→10）、双引擎顺序协同（主稿 + 只读第二列 + `ensemble` 补漏，≥12GB）、人声分离默认仅 VAD（歌曲段 CER 24.26%→21.32%，对白段与 plain 持平）。记录：[contracts/in-progress.md](contracts/in-progress.md) | 见 `git log` |
| 2026-11-17 | **核对台专业剪辑操作**：←/→ 逐帧（ffprobe `video_fps`，纯音频/未知按 30fps）、⌘←/⌘→ 逐秒、Q/E 入点/出点、W 切割、⇧Space 试听、N 磁吸参考线、⇧Z 全片切换、1/2/3 倍速（⇧2 归 1×，preservesPitch）。新增 `allowOnControls`（按钮焦点仍可步进，输入控件让位）与方向键导航守卫；高速连按以同步 `play.time` 为基准。纯逻辑抽到 `lib/frameStep|transport|cueEdit|cueSnap|timelineView|playbackRate`，`store.svelte.ts` 未增行，ReviewView 3802。契约：`contracts/review-console.md` §3.4.6；回归：5 个纯函数单测 + `tests/test_media_probe.py` + `tools/shots/verify_review_transport.mjs` | 见 `git log` |
| 2026-11-17 | **核对台字幕剪贴板（复制 / 粘贴）**：气声这类「偶尔才转对一条」的句子，选中后 `⌘⇧C`（或检查器复制按钮）把原文 + 时长 + 各语种译文（含 `base`）放进应用内剪贴板；播放头移到目标处 `⌘⇧V` 新建一条，起点=播放头、长度沿用原句，片尾不够才收短，与邻句重叠只提示不改邻句。一次插入一步历史（⌘Z 原文与译文一起退）；跨片粘贴只写当前会话已有的译文轨。纯逻辑 `lib/cueClip.ts`，状态 `lib/cueClipboard.svelte.ts`，草稿提交桥 `lib/cueDraftCommit.ts`；`store.svelte.ts` / `ReviewView.svelte` 不增行。契约：`contracts/review-console.md` §3.4；回归：`desktop/test/cueClip.test.mjs`、`tests/test_server_cue_paste.py`、`tools/shots/verify_cue_clipboard.mjs` | 见 `git log` |
| 2026-11-17 | **批量清理标点改口径（v2）**：用户报障「句中 `、` 被换成空格，看着跟没清一样」「行尾 `…` 默认不动」。改为句中标记默认直接删除（紧邻英文 / 数字才补半角空格）、行尾省略号默认清、纳入半角 `｡､`；旧口径降级为面板选项（半角 / 全角空格，省略号全部删 / 保留）。预览标红改由规则层的 `markedSpans()` 计算，不再在组件里另写正则；偏好换 `kikusub.punctClean.v2`。契约：`contracts/review-console.md` §3.4.4；回归：`desktop/test/punctuation.test.mjs`（21 例）、`tools/shots/verify_punct_clean.mjs` | 见 `git log` |
| 2026-11-16 | **另一引擎复核改版**：复核引擎从「当前引擎的反面」改为用户可选（`core/engines.EngineSpec.reviewable` 能力位，接口不再写引擎白名单；候选按同语种 + 未停用 + 已下载筛选，偏好存 `localStorage`）；上下两版加逐字差异高亮（`lib/textDiff.ts`，与 `core.dual_review.char_ops` 同口径）；两张卡各加 TTS「朗读」，与上方「试听原声」构成三方对照；卡片抽成 `components/SecondOpinionCard.svelte` 并按 TTS 面板的视觉语言重做。契约：`contracts/review-console.md` §3.4.5 | 见 `git log` |
| 2026-11-15 | **断句重排分段计划冻结修复（P0+P1）**：用户报障「双源 A+B 覆盖两段后点一下底稿『单源』再切回双源，4 段变 3 段、第三段草稿无处可粘」。根因：冻结键里塞了 `source`（还有 `dual.count`），覆盖过两段后重切用的是已改过的表；副因：视图挂载即 `resetReshape()`（切视图重建组件），以及 `applied` 用展示区间 `"from-to"` 当 key。修法：冻结键只认「媒体 + 做法 + 第二版身份 + 有没有稿」；已开工只挂失效横幅不重切；段身份改原稿起条号；⌘Z 撤掉自家那次覆盖时同步回退标记；`cuesRevision` 侦测外部改动；计划快照可恢复；进页只在换媒体时重置。纯函数抽到 `lib/reshapePlan.ts`（`desktop/test/reshapePlan.test.mjs` 12 例）。端到端复现与验收：新增 `tools/shots/verify_reshape_flow.mjs`（`--screenshot` 静默路径，501+516 条真实界面，14+10 条断言；旧构建 4→3 复现，新构建段轨 / 勾选 / ⌘Z / 失效横幅 / 恢复按钮可见性全通过）。契约：`contracts/ai-proposal.md` §3.7.6 | 见 `git log` |
| 2026-11-15 | **AI 三页两处手感修复**：润色双源的分段轨点击只显示该段字幕（表格 / 复制 / 粘贴同一范围，解析后停在本段、不再自动跳段、换段清空粘贴框）；双引擎复核点时间码去核对台后，按 ⌘4 / 侧栏回来恢复滚动位置并高亮刚点的那一行（`lib/scrollMemory.ts`）。契约：`contracts/ai-proposal.md` §3.7.3 | 见 `git log` |
| 2026-11-15 | **设置页重构**：`SettingsView.svelte` 2032 行 → 149 行的页签骨架，四页签（引擎与模型 / 外观与朗读 / AI 与技能 / 环境与诊断）拆到 `views/settings/`，纯逻辑在 `lib/settings/`；三主题 × 四页签 + 680×900 取证矩阵 | 见 `git log` |
| 2026-11-15 | **断句重排（整份换稿）车道**：外部模型给完整 SRT，按原稿索引区间整段替换，条数/切分/时间码/文字均可变；体检只标注不拦路，条数腰斩二次确认，digest 守卫。契约：`contracts/ai-proposal.md` §3.7.6 | 见 `git log` |
| 2026-11-15 | **核对台批量清理标点**：`lib/punctuation.ts` 纯规则（零 import）+ 浮层三入口（顶栏 / `⌘⇧L` / 编辑菜单），只清原文轨、整轨一步历史。契约：`contracts/review-console.md` §3.4.4 | 见 `git log` |
| 2026-11-15 | **整片 / 区间人声分离**：`separation_range()` 统一算窗口（只填一端取片头/片尾、长片自动分段），区间「替换选区」补请求层校验（缺起点 422，不再误清整表）。契约：`contracts/review-console.md` §3.4（结果处理三档） | 见 `git log` |
| 2026-11-15 | **双引擎复核与工作流重构 S1–S4**（原 P1-7）：删批量复核入口、第二版本进第二列做 diff、双源 AI 润色、导航按工作流重排。记录：[双引擎复核与工作流-需求-2026-11.md](双引擎复核与工作流-需求-2026-11.md) | 见 `git log` |
| 2026-11-15 | svelte-check 存量类型错误从 10 降到 6（基线文件同步下调） | 见 `git log` |
| 2026-11-14 | 中文引擎（SenseVoice / FireRed）首轮标定：修 sherpa 相对时间戳当绝对时间（SenseVoice CER 69.41%→6.80%）、`_extend_to_marks` 双重 start（39 字/5.8s 条）、空格切点与 `E / SIM` 劈词；新增能量对齐（FireRed 边界 F1 0.511→0.543）与 jieba 词边界兜底（词内切点 3.7%→1.0%）；默认参数 sensevoice 10s/14 字、firered 20s/14 字。记录：[转录标定-中文-2026-11.md](archive/转录标定-中文-2026-11.md) | 见 `git log` |
| 2026-11-13 | FireRed 原生接 FireRedPunc 标点恢复（ONNX 162 MB，随引擎下载到 `punc/`）；无句读时在切字幕前补标点，中文分句加 soft-max（标点只晚几个字时把当前条放长，不硬切词） | 见 `git log` |
| 2026-11-13 | 新增两个可选装中文引擎：SenseVoice-Small（230 MB，token 时间戳）与 FireRedASR2-AED（1.2 GB，无时间戳按字分时）；走 sherpa-onnx / ONNX / CPU，默认停用、权重按需下载；注册表 + `family` 分派让未知引擎不再静默退回 Whisper | 见 `git log` |
| 2026-11-13 | 导入页「最近打开」支持图标画廊（列表 / 图标切换、偏好持久化、封面悬停浮层）；顺带修掉冷启动时缩略图请求早于握手、401 后永久消失的 bug | 见 `git log` |
| 2026-11-13 | 归档过期 AI 开发文档、契约补齐 D-1～D-6 与 A1–A8、清理工作区 | `1767bb4` |
| 2026-11-13 | 发版四步规范 + `preflight.sh` + CI `release-tag` + 分支模型（`main` 主线） | `cd772d5` |
| 2026-11-13 | 主链路 e2e、`npm run check`（tsc）、svelte-check 基线、CI `desktop` job、`review.md` + PR 模板 | `2ba5712` `5fd25b0` `7132b41` |
| 2026-11-13 | 补 `svelte.config.js`（此前 svelte-check 根本没在查），基线 33 → 10 | `7b3b1a9` |
| 2026-11-13 | 文档巡检测试、待办单一入口、方案模板、验证时机矩阵、pytest marker | 见 `git log` |
| 2026-11-13 | 删掉 5 个死导出（`tcSrt` / `endpoint` / `TtsVoice` / `aiFinalText` / `enabledEngines`——后两个各有一份**活的**内联实现） | 见 `git log` |
| 2026-11-13 | 静默截图当次产出进 gitignore（`docs/images/shots/current/`） | 见 `git log` |
| 2026-11-13 | 覆盖率报告：`tools/check/coverage.sh` + `pytest-cov`；当前 core+server 73%（不设门槛，见脚本头注释） | 见 `git log` |
