# 提示词模板、成片导出与手动代理

> 从 `AGENTS.md` 拆出（2026-11-13）。提示词模板库、成片导出、手动代理、媒体 Range 与日志清理。总索引见 [AGENTS.md](../../AGENTS.md)。

---

### 3.8 提示词模板、成片导出与手动代理（2026-11 新增）

#### 3.8.1 提示词模板库

- 模板是普通 JSON，默认与 `settings.json` 同级（`prompts.json`，
  `KIKUSUB_PROMPTS_PATH` 可覆盖）。**2026-11 起分三个互不混杂的分类**：
  - `polish_single`（单源润色）：`{{SRT}}` / `{{RANGE_HINT}}`；
  - `polish_dual`（双源润色）：`{{SRT_A}}` / `{{SRT_B}}` / `{{RANGE_HINT}}`；
  - `translate`（翻译）：`{{SRT}}` / `{{LANG}}`。
  内置模板各分类至少一条；用户修改会持久化，删掉文件恢复出厂。
  2026-11-15 起 `polish_dual` 多一条内置「歌曲歌词润色」：副歌重复段互校、
  统一汉字/假名/英文用字，**仍保持 A 的条数与时间轴**（不开口子补句）。
- 分类各自记住选中项：`selected`（翻译，兼容旧文件）、`selected_polish_single`、
  `selected_polish_dual`。旧 `prompts.json` 里没有 `category` 的模板归入 `translate`；
  跨分类 `select` 会 422。
- 正文占位符兼容旧版 `__SRT__` / `__LANG__`。**没有 SRT 占位符时自动把当前字幕
  追加到末尾**，所以纯指令模板也能直接用。分段提示词会替换
  `{{RANGE}}` / `{{RANGE_HINT}}`；旧模板没有范围占位符时，范围说明会加在正文最前面。
- 手动通道 `GET /api/ai/prompt` 现在接受 `template_id`，缺省用当前选中模板；
  解析回来的 SRT 仍然**只按顺序取文本**，序号/时间戳全部丢弃（D-1 不破）。
- 界面：侧栏「提示词库」；单击选中、双击就地编辑；保存后 AI 优化台的
  「复制提示词」立刻用新内容。禁止把模板内容写进 `settings.json` 或日志。
- **润色也能走手动通道（2026-11）**：`GET /api/ai/prompt?kind=polish` 返回内置润色提示词
  （`core.ai_polish.build_manual_prompt`，带 SRT），`POST /api/ai/from-srt` 的 `kind=polish`
  只按顺序取文本、时间轴仍用当前 cue。润色不要求 API Key，也不绑定「AI 优化」开关。
- **单条禁硬换行与拟声区分（2026-12-07）**：内置断句重排模板（`RESHAPE_SINGLE_CONTENT` /
  `RESHAPE_DUAL_CONTENT`）与翻译模板（`core/prompts.py` + `core/ai_translate.py`）明确规定
  每条口语字幕必须为单行、禁止行内 `\n`（超长句拆条而非折行），并区分口语语气词与纯口腔/舔舐拟声独立条；
  入轨解析与 API 译文链路默认开启可关闭的句内换行折叠（跳过 `>7s` 静态多行提示卡）。

#### 3.8.2 成片导出

> 按「管线 → 码控 → 画面处理 → 性能档位 → 右栏排版（3.8.2.2）→ 舞台几何（3.8.2.3）」组织。
> 每条都带当时的实测数字，**改之前先跑同口径基准**，不要在个别样例上说「看起来差不多」。
> 定长验收一律走 `tools/shots/verify_export_*.mjs` 的几何断言，不靠肉眼看。

- **不要依赖 ffmpeg 的 `subtitles` / `ass` 滤镜**：Homebrew 的 ffmpeg 默认没有
  libass/freetype（本机 9.0.2 实测没有）。硬字幕走 Pillow 透明精灵 + ffmpeg
  `crop` 时间表达式 + 单个 `overlay`；每批最多 60 句（240 句时 FFmpeg 会报
  `Failed to configure input pad`），块高固定，第 0 块是空白。
- **双语硬字幕烧录专用分隔协议（2026-12-07 加固）**：`core/i18n.py` 提供 `BILINGUAL_SEP`（`\x1f`）
  与 `bilingual_burn_cues()` / `pack_bilingual_text()` / `split_bilingual_text()`，`core/video_export.py`
  经 `resolve_bilingual_burn_lines()` 解析双语主/副行——严禁把原文与译文用普通 `\n` 拼接后再
  `splitlines()`，彻底杜绝「原文带 `\n` 时下半句日文串入底部中文主行」与「未翻译多行提示卡被误劈为双语」。
- **方向与色彩探测（2026-12 修复）**：`server/media.py::_probe()` 与 `core/video_export.py::probe_source()`
  统一读取 `side_data_list` 中的 Display Matrix `rotation`（及旧容器 `tags.rotate`），
  用 `display_dimensions()` 得出转正后的真实显示宽高（例如 iPhone 4K 竖屏编码 `3840×2160` + `rotation=-90`
  统一按 `2160×3840` 竖屏处理，彻底避免被 FFmpeg autorotate 后再强拉成横屏）。同时探测
  `pix_fmt / color_space / color_transfer / color_primaries / is_hdr / hdr_format`。
- **画幅比例、构图填充与按短边定档（2026-12 新增）**：
  - `aspect` 支持 `source / 9:16 / 16:9 / 3:4 / 4:5 / 1:1`；非原比例时支持 `fit_mode` =
    `cover`（居中裁切满屏）/ `blur`（完整主画面 + 1/4 降采样高斯模糊背景）/ `pad`（黑边保留）。
  - 分辨率按**短边**定档（9:16 竖屏 `1080p` = `1080×1920`，`4K` = `2160×3840`），源短边更小时仍不无意义放大；
    文件名按实际输出短边落字，不骗人（非原画幅追加 `.9x16` 等标签，HEVC 追加 `.hevc`）。
  - `style_metrics()` 对竖屏以短边为字号参考，避免竖屏字幕过度膨胀。
- **HDR → Rec.709 SDR 色彩空间转换（2026-12 新增）**：`color_space` 支持 `auto`（默认：HDR 自动映射
  为标准 Rec.709 SDR，SDR 原样保留）/ `bt709` / `keep`。运行时探测 FFmpeg 滤镜能力：内置静态 FFmpeg 9.1
  带 `zscale` 时走 `zscale + tonemap=hable`，Homebrew FFmpeg 缺 `zscale` 时自动回退 `colorspace=all=bt709`，
  并显式写入标准 `bt709` 元数据，杜绝 8-bit 视频残留 `bt2020/arib-std-b67` 标签导致偏色发灰。
- **码控两态：画质优先（CQ）/ 码率优先（ABR）**（2026-12 新增，Wave 5 重做口径）：
  - `ExportOptions.rate_control` 两态，默认 `quality`（恒定质量）。**体积不是输入**：
    同长度两个源可以差 60%，所以 `plan_export()` 在 CQ 下返回 `video_bitrate=0` +
    `bitrate_estimated=True`，界面照实说「体积待试算」，**不许编一个数字**。
  - **感知 5 档**（`core/export_codec.py::QUALITY_TIERS`，界面只列这 5 个）：
    `compact`(12) / `standard`(38，默认) / `high`(58) / `near_lossless`(79) / `archive`(95)，
    每档同时给出 x264 CRF、x265 CRF 与 VT `-q:v`（24/21.5/19.5/17.5/16 · 26/23/21/19/17 ·
    66/71/76/80/82）。旧 key `small / balanced / high / ultra` 由
    `LEGACY_PRESET_ALIASES` 平滑映射（四个旧档位的实测画质刚好落在
    compact/standard/high/near_lossless 上），历史快照与 CLI 不破。
  - **统一画质刻度 `quality` = 0–100（高 = 好），但只映射「有效安全带」**：
    滑杆 1–100 → x264 `RF 25.0 → 15.5`、x265 `RF 27.0 → 16.5`、VT `q 58 → 84`
    （`_CRF_ANCHORS` / `_VT_Q_ANCHORS` 分段线性插值）。旧曲线 `51 - 0.35q` 在左端给
    `RF 51`（马赛克），是用户报障「画质 0–100 误导」的根因，**禁止恢复**。
    软编与硬编刻度方向相反，**禁止**把同一个数字同时传给 `-crf` 和 `-q:v`。
  - **CQ 下编码参数只给 `-crf`（软编）或 `-q:v`（硬编），绝不带 `-b:v` / `-maxrate` / `-bufsize`**：
    带上限等于给复杂画面设天花板，那就退回「恒定码率把画面压崩」的老问题。
  - **ABR 是平均码率，不是恒定码率**：`-b:v` + `-maxrate 1.45×` + `-bufsize 2.5×`，
    峰值允许冲高、简单画面把余量还回来。实测硬编 2/4/8 Mbps → 2.007/4.011/8.014（误差 <0.2%），
    所以**不做 2-pass**（单遍 vs 两遍：4.03 vs 3.97 Mbps，只准 0.1% 却慢一倍）。
  - `bitrate_kbps = 0` 时回退到档位阶梯（`compute_video_bitrate()`，按有效像素面积 / 帧率 / 编码效率算，
    竖屏 1080×1920 不再误套 4K 码率），保证老请求与「自动」口径不变。
  - **ABR 防呆护栏**（Wave 5）：`safe_bitrate_window()` 用 `bpp` 下限推安全区间
    （H.264 `0.055` / H.265 `0.038` bits/px/frame；1080p30 H.264 ≈ 3.4 Mbps），
    `bitrate_health()` 判 `low / ok / high`（`low` = 会明显糊块，`high` = 高于原片 1.5 倍白占体积）。
    `plan_export()` 回 `source_video_bitrate / bitrate_bpp / safe_min_kbps / safe_max_kbps /
    bitrate_health / bitrate_hint`，界面给「原片 0.7× / 1.0× / 1.25×」快捷档与一键修正按钮。
    **禁止**只给一个裸 kbps 输入框而不给原片码率参照。
  - **CQ 的体积只能采样试编**：`POST /api/export/estimate` → `estimate_output_size()`
    取片长 15% / 50% / 85% 三处各 6 秒，用**最终解析出的引擎**（硬编 / 软编）真编后按
    「样本字节 / 样本秒数 × 全片」外推（1080p 约 2–4 秒）。界面显示 `≈ 46.5 MB（±20%）`，
    没试算就写「随画面浮动」，**不许拿码率反推**。
  - 文件名带码控标签：CQ 为 `.cq38`（滑杆值）、ABR 为 `.8M`；仅封装仍沿用旧档位名（画质无从谈起）。
- **硬字幕管线：单路 `ffconcat` 透明字幕流（2026-12 重做，取代精灵图）**：
  - 每句非空字幕各渲染一张紧凑透明 PNG（`ThreadPoolExecutor` 并行，worker 数随性能档位
    `quiet=2 / balanced=4 / max=min(8,cores)`），按精确起止时间写一份 `ffconcat`
    （`ffconcat version 1.0` 头 + 空白间隔用 `blank.png` + 末尾补一张兜底帧），
    FFmpeg 只多挂 **1 个输入** + **1 次 `overlay`**。
  - **禁止退回**「一批精灵图 + N 路 `-loop 1` PNG 常驻输入 + N 层嵌套 `if(between(...))` 的
    `crop` + N 级 `overlay`」：即便 `overlay` 带 `enable`，上游 N 路解码与表达式仍持续求值，
    这是长片 burn 慢的主因。删掉 `ffconcat` 头或末尾兜底帧会让最后一条字幕被截断（实测
    声明 10s 只出到 3.03s）。
  - `overlay` 前统一 `format=rgba` 并 `fps` 对齐源帧率、`shortest=1`；逐帧抽检误差 ≤ 1 帧。
  - **concat 尾部必须补到整片结束**（不是「最后一句之后 0.1 秒」）：`overlay` 带
    `shortest=1`，concat 流先结束会把输出一起截断——实测 6 秒源片只出到 5.23 秒，
    最后一个镜头被砍掉。回归：`tests/test_export.py::test_burn_subtitle_timing_and_full_duration`
    （同时锁紧挨两句、0.1 秒超短字幕、句后立刻消失、成片总时长）。
    `burn` 的章节输入序号 = `1 + 精灵/附加输入数 + (concat 流存在则 1)`。
  - **图层高度必须除以 `sprite_scale` 还原**（2026-12-14）：`block_h` 是绘制分辨率下的
    高度，漏除就得到「宽 2×、高 1×」的 2:1 压扁字幕。`sprite_scale` 只在
    `export_compose.sprite_scale_for()` 决定（动态短边 >1440 用 0.5，**静态封面 >2160 才降**）；
    静态封面的 `src_w/src_h` 传 `plan` 尺寸（`prepare_cover_frame` 已是最终帧）。
    回归：`test_export_still.py::test_still_2000x1500_burn_does_not_squash_text`。
- **编码引擎三态与性能三档**（2026-12 重建；Wave 5 把「引擎」与「性能」解耦）：
  - **编码引擎 `encoder_engine`（默认 `auto`）**：`auto` 的推荐口径由
    `export_codec.resolve_engine()` 决定 —— H.265 走硬编；H.264 画质优先在 `quiet`
    走硬编、其余走 **libx264 CRF**（同体积暗部/纹理优于硬编 CQ）；H.264 码率优先走硬编。
    `hardware` / `software` 为强制指定；没有 VideoToolbox 的平台（Linux/CI）一律回落软编。
  - **性能档位只决定资源占用，不再换画质**：`quiet` = `-power_efficient 1` + 2 滤镜线程
    + nice 10；`balanced` = 全速硬编 / `libx264|libx265 -preset medium` + nice 5；
    `max` = `-power_efficient 0` + 不限线程 + nice 0。**`max` 档禁止再塞
    `-prio_speed 1`（高画质档）或把 H.264 降成 `veryfast`**——那是用户报障的「性能拉满
    反而更糊」。仅「码率优先 + 低于 high 档」的速度导向组合允许 `-prio_speed`。
  - **VideoToolbox 增强参数（探测后启用，探测不到自动省略）**：两路硬编统一
    `-spatial_aq 1`（空间自适应量化），`h264_videotoolbox` 额外 `-coder cabac`。
    **SDR 一律 8-bit，main10 只给 HDR「保持原色彩」**：W5-1 实测同 q 下 10-bit 体积
    +40%～75%（q55 3.06→5.48 Mbps、q62 4.38→8.70 Mbps）；按等 VMAF 虽省约 14%，
    但要把 q 整体下移约 12 点且随素材漂移，体积不再可预测。
    回归：`tests/test_export_codec.py::test_10bit_is_reserved_for_hdr_passthrough`。
  - **同尺寸同比例绝不插 `scale`**：`compose_video_filter()` 在 `src_w==dst_w && src_h==dst_h`
    时直接 `setpts + setsar`，跳过 `scale=…:flags=lanczos`。旧实现无条件缩放，逼每帧
    `GPU→CPU` 拷贝 + 6-tap 重采样 + 回传。
  - **macOS `soft` 零拷贝**：`platform == Darwin` + `mode == soft` + 非 HDR 映射 +
    `aspect == source` + 分辨率不变 + **解析出的引擎是硬编**时，加
    `-hwaccel videotoolbox -hwaccel_output_format videotoolbox_vld`，**不加 `-pix_fmt`、
    也不加 `-color_*`**（两者都会让 FFmpeg 插 `auto_scale`，报
    "Impossible to convert between videotoolbox_vld and yuv420p"），帧全程留在
    Apple Media Engine 显存里直入硬编。自动回退链保持：零拷贝硬管线 → 硬解+硬编 →
    软解+硬编 → 软解+软编。
  - **`-allow_sw 0`**：硬件编码候选一律禁软回退，失败由外层 `variants` 显式回退到
    `libx264`/`libx265`。旧 `-allow_sw 1` 会在参数不兼容时静默切到极慢的软件实现。
  - **回退必须留痕、不许静默**：每次回退记一条 `log.warning`，写明第几次尝试 / 共几次、
    模式 / 编码 / 档位与失败原因最后一行；成功后再记一条 `log.info` 说明实际管线
    （`零拷贝=…  音频直通=…`）。「怎么突然这么慢」必须能在日志里查出来，
    回归见 `tests/test_export_pro.py::test_hardware_fallback_leaves_a_warning`。
  - **`-threads N` 禁止用于限速**：它同时钉死解码、滤镜与软编帧线程（实测 `libx264
    -threads 2/4` 把 3.5s 拖到 7.5s）。三档只收敛 `-filter_threads`，编码器线程交还 FFmpeg，
    其余靠 `nice`。
  - **音频直通**：源音轨是 AAC/MP3/AC3/EAC3/ALAC 时 `-c:a copy`，不再整片重编。
  - **禁止**混用 `taskpolicy -b` 锁 E 核（实测 `zscale` 掉速 10 倍）。
  - 基准分成两支，都要跑：
    - `tools/eval/bench_export_quality.py` 量**画质**（VMAF/SSIM/体积/bpp，同段 FFV1 无损对拍）；
    - `tools/eval/bench_export.py` 量**速度**（soft/burn × 编码 × 三档）。
    改编码参数必须重跑并同步 `_baseline_speed_x()` 与 `docs/export-benchmark-2026-12.md`。
- **进度与完成态：固定 64px 任务条 + 清单弹层（2026-12-10 重做）**：
  舞台底部不再是「规格卡 / 进度卡 / 完成卡」三张可增可减的卡，而是**一条永远
  存在、永远 64px 的任务条**（`components/export/ExportStageStatus.svelte`）。
  理由见 §3.8.2.3：底部内容一变高，上面的视频区就被挤压一次，切模式时黑框上下横跳。
  - 四态同高：**空闲**（`输出规格 … / 预计 …` + `⚠ N 条提示`）、**进行中**
    （`⟳ 正在导出… 42% · 剩约 8 分 · 第 2/3 章` + 进度条 + 取消）、**完成**
    （`✓ 导出完成 2 个文件 · 共 2.9 GB · 805.8s` + 一个定位按钮 + 文件清单）、
    **失败**（`⚠ 导出失败：…` + 输出目录）。
  - 每行 `white-space: nowrap`；可变部分（文件名、错误、路径）`text-overflow: ellipsis`
    并给 `title` 全文。**禁止**任何一行折成两行。
  - 警告不再占一行：`plan.warnings` + MKV 容器提示 + 分章降级提示合并成一颗
    `⚠ N 条提示` 按钮，点开是 `PopoverControl` 浮层（portal，祖先 `overflow:hidden`
    裁不到）。**警告条数变化不得改变舞台高度**。
  - 完成态的文件清单走 `ModalSheet`（`title="本次导出产物"`）：每行 = 类型徽标
    （MP4 / MKV / SRT）+ 文件名（单行省略）+ 体积·时长 + 定位按钮；副标题
    `N 个成片 · M 个文件`（**只数成片**，字幕单独计）。
  - **只留一个定位入口**：单文件 =「在访达中显示」（`open -R` 选中文件）；
    多文件 =「打开输出文件夹」（`open` 目录）。文案与行为一起变，屏幕上永远只有一个。
  - 三条读数唯一实现在 `desktop/renderer/src/lib/exportDone.ts`
    （`doneRows` / `doneHeadline` / `donePrimaryLabel` / `doneSheetSubtitle`），
    组件只渲染，**禁止**在模板里拼「几个文件 / 多大 / 多久」。
    `doneHeadline` 读 `result.outputs` 逐项求和，不是读 `result.size`（批量结果里
    `result` 本身是首段的副本）。`result.outputs` 为空时退回 result 本身（旧内核）。
  - Dock 主按钮在 `result` 存在时文案是 **`重新导出`**（不是「再导一份」），
    `title` 写明「会再生成一份带 (2) 的新文件，不覆盖上一份」。
  - 进度字段仍来自 `lib/exportProgress.ts`（纯函数）：`eta_s` / `batch_index` /
    `batch_total` / `current_label`，store 只做一次赋值——**禁止**把文案拼装散回组件。
  - 回归：`tools/shots/verify_export_stage_height.mjs`（切模式 9 次、告警 0/1/3 条、
    真跑一次导出进完成态、最小窗视口内，视频区高度 max−min ≤ 1px）、
    `desktop/test/exportDone.test.mjs`（单文件 / 多文件 / 带字幕 / 0 输出兜底）。
- **进度回报带实时 ETA（2026-12 新增）**：`_progress_reader` 用指数滑动平均倍速算
  `eta_s`（0.7 旧 + 0.3 新，避免剩余时间乱跳）与 `avg_speed`，随 `on_progress` 的
  `extras` 透传；`plan_export()` 的估算改为 `estimate_speed_x()` 按模式/编码/分辨率/HDR
  逐层打折的实测基准表，不再写死 `{quiet:2.0, balanced:2.9, max:3.8}`。
- **多章节范围（2026-12 新增，D1）**：`ExportOptions.segments`（`core.clip_range.ClipSegment`）
  + `split_by_chapter`；`clip_start/clip_end` 100% 向后兼容。
  - **相邻归并只服务「合并导出」**：`plans_segments()` 先把重叠段合并，**仅当
    `split_by_chapter=False`** 时再把间隔 ≤ 0.5s 的相邻章节合并成单段直切（零拼接开销），
    此时 `plan.segments == []`。`split_by_chapter=True` 时**禁止归并**——首尾相接的
    两章也必须各出一个文件（2026-12-10 修的 P0：旧实现先归并再判断分章，两章并成一段
    后 `<2` 返回 `[]`，于是「说 2 个给 1 个」）。`window()` 用同一口径，否则分章时会
    返回一个「合并窗口」的假象。
  - **产物数一律以 `plan.output_count` 为准**：前端不得用 `clip.segments.length` 推算
    （`ExportView.svelte` 的 `plannedOutputs` 读 `plan.output_count`，未回来时才按段数
    乐观显示）。分章被后端降级成单段时给一条「所选章节首尾相接…将合并为 1 个成片」。
  - **完成态的 `N 个文件` 读 `result.outputs.length`**（只数成片，字幕单独计），
    见上文任务条口径与 `lib/exportDone.ts`。
  - **不相邻多章合并**：逐段按同一编码参数切编到 `seg_NN.mp4`（段内不嵌字幕）→
    `-f concat -safe 0 -i list.txt -c copy` 无损拼接 → 一次 remux 注入重排后的字幕与
    `ffmetadata` 章节（字幕按各段累计时长 `acc_offset` 顺延）。
  - **按章拆分**（`split_by_chapter=True`）：单槽任务内逐章调用单段实现，各章独立产物
    + 独立 SRT；取消时**已完成的整章文件保留**并在 `result.outputs` 列出。
  - `ExportPlan` 回传 `segments` / `output_count`（合并=1、拆章=N）/ `pipeline_hint`；
    结果在拆章时带 `outputs: [{path,name,size,duration,label,srt_path,batch_index}]`。
  - 字幕侧 `POST /api/cues/export` 同样接受 `segments`，多段时按拼接后的时间轴重排
    （`keep_absolute_timeline` 仍保留原片绝对时间）。
  - 回归：`tests/test_export_segments.py`（相邻归并仅合并态、首尾相接按章仍出 N 个、
    跨章拼接重排、copy 拼接、按章拆分、重名不覆盖、字幕多段导出）。
- **右侧检查器 2 页签与底部 Dock（2026-12 重做，D2）**：右栏只有「导出成片 | 导出字幕」，
  **不再有「字幕样式」平级页签**——字幕样式是 burn / ASS 的子配置，由
  `components/export/ExportStyleInline.svelte` 内联展开（6 预设网格 + 字号/边距 + 详情折叠，
  原生 checkbox 一律用 `ToggleSwitch`）。
  - **导出成片页**三层结构：核心导出（形式 / 字幕轨 / 规格 / 章节 / 随片 SRT）常驻展开；
    画幅 / 编码 / 色彩 / 性能收进「高级设置」折叠区，折叠头一行实时摘要
    （`原比例 · H.265 · 自动色彩 · 平衡`，HDR 原片加徽标）。`copy` 模式收起全部画质参数，
    只留一行「无损原画复制」。选 `soft` 且未改画质时给一条可点提示：「只需加字幕不改画质？
    改用『仅封装』」。
  - **导出字幕页**：格式 / 轨道 / 译文语种 / 时间轴坐标（归零 ↔ 保持原片，对接
    `keep_absolute_timeline`）/ 最近导出；`ASS` 时挂同一个 `ExportStyleInline`。
  - **底部 Dock 永不滚出首屏**：目录行（截断 + 更改 + 打开）、单行摘要、语义化主按钮
    （`开始导出` / `导出本段成片` / `合并导出 N 个章节` / `按章导出 N 个文件` / `导出字幕`）。
    摘要多章时写明「N 个章节 · 合并为 1 个成片」或「按章拆分 N 个文件」。
  - **范围胶囊文案只有一处实现**：`lib/exportSegments.ts::scopeChipLabel()`，
    形如 `全片 · 982 条` / `章节二 · 320 条` / `2 个章节（合并） · 512 条` /
    `2 个章节（分章） · 512 条` / `自定义 37:02 → 2:12:30 · 512 条`。弹层、波形、主按钮
    都读同一份状态，禁止各拼一套。
  - **弹层必须 portal**：`.scope-panel` 用 `lib/popoverAnchor.ts` 的 `anchorPopover`
    挂到 body，组件内**不许再写 `position` / `z-index`**（卡片头在 `overflow:hidden`
    的舞台里，绝对定位会被裁；守卫是 `desktop/test/popover-portal-guard.test.cjs`）。
  - **回归**：`tools/shots/verify_export_layout.mjs`（几何：无手输时间框、2 页签、
    无横向溢出、最小窗 1080×680 下裁切台与规格卡不出视口）与
    `tools/shots/verify_export_interactions.mjs`（交互：缩放等效倍率、多章四处同步、
    拖选同步、叠字随样式实时变化、全模式可看、显隐开关）；纯逻辑单测在
    `desktop/test/exportSegments.test.mjs`（含「normalizeClip 必须保留 segments」）与
    `desktop/test/exportStyleRender.test.mjs`（含前后端比例常量对账）。
- **监看与波形裁切台（2026-12 重做）**：导出页左侧是**唯一**的画面监看区，
  不再有「成片监看」标签与「互动画面 / 字幕精渲 / 字体特写」切换；**所有模式**都实时叠字
  （`burn` 1:1 复刻字体/字重/字号/描边/阴影/边距/双语副行，`soft`/`copy` 用清爽默认样式），
  右上角一键显隐。`ExportTrimTimeline` 复用 `/api/media/{id}/peaks`，滚轮用与核对台相同的
  `Math.exp(deltaY * …)` 连续缩放 + 对数缩放滑杆 + 视窗动态重采样，波形可直接拖选范围、
  章节色条可点击多选，`I / O / Space / [ / ] / , / . / X` 快捷键保留。
- 三种模式：`burn`（重编码 + 烧录）、`soft`（重编码 + `mov_text` 软字幕）、
  `copy`（`-c copy` + 软字幕，MP4 不兼容时退回 MKV）。`copy` 模式忽略画幅/分辨率/
  码率，规划里要明确告诉用户。
- 音频 AAC（短边 ≥720p 192k，否则 128k）；写 `.part` 再原子 rename；`JobManager` 单槽，kind=`export`。
- **进度与取消（2026-11 修复）**：ffmpeg 命令必须带 `-nostats -progress pipe:1`，
  `core/video_export._progress_reader` 用读线程 + 队列轮询，每 150ms 检查取消令牌。
  旧实现没有 `-progress`，stdout 永远没有数据：进度停在 0%，取消也要等 ffmpeg 自己跑完。
  精灵渲染阶段同样要报进度（0–10%）并在每批前检查取消/关机状态。
- **不能留下孤儿 ffmpeg（2026-11 修复）**：Electron 以 `detached:true` 启动 sidecar
  （新进程组），退出时 `kill(-pid)` 覆盖整棵树；主进程退出路径必须
  `await stopSidecarAndWait()` 后再 `app.exit`，不能只发信号就走。
  sidecar 侧：`_KikuSubServer` 在 SIGTERM/SIGINT 时先 `jobs.cancel_all()`，
  再 `begin_shutdown()` + `terminate_all_processes()`；`core/procutil` 的
  `SPAWN_LOCK` 保证关机开始后不会再出生新的 ffmpeg；`server/__main__.py` 还有
  父进程看门狗（Electron 崩溃/被强杀时 sidecar 在 2s 内自杀）。
  **禁止**把这些改回裸 `subprocess.run` 或只 `child.kill()`。
- **章节 / 时刻点写入（2026-11-20 新增）**：
  - 导出页开关「写入章节标记」走 `setExportChapters()`（红线 8：进统一历史），
    有标记时默认开，徽标显示当前标记数；`ExportOptions.write_chapters` 是唯一开关，
    `GET /api/chapters` 的 `chapters` 是**实际会写进容器的区间**。
  - 后端 `core/chapters.py` 按 `start` 排序并处理衔接/防重叠：时刻点 = 下一个标记
    起点或片尾；区间不超过下一个起点；首个标记晚于 0 时补「开场」——MP4 的章节
    是文本轨，ffmpeg 会把首章拉回 0，不补的话真实起点会丢。
  - 生成 `;FFMETADATA1` + 每章 `[CHAPTER] / TIMEBASE=1/1000 / START / END / title`，
    值里的 `\ ; # =` 与换行按 ffmetadata 规则转义（换行 = 反斜杠 + 真实换行）；
    临时文件写好后追加为**最后一个输入**，再用 `-map_chapters <输入序号>` 注入。
  - 三种模式都支持：`burn`（字幕精灵输入在前，序号 = 1 + sprite 数）、
    `soft` / `copy`（序号 = 2）。「仅封装」因此几秒就能出带章节的 MP4/MKV，
    不重编码、画质无损。
  - 回归：`tests/test_export_chapters.py` 用 `ffprobe -show_chapters` 读回容器，
    逐条核对标题 / 起止 / 有序不重叠（IINA 等播放器能直接跳转）；`burn` 用例在没有
    中文字体的机器上按 marker skip。
- **片段导出（2026-11-20 新增）**：导出页「导出范围」（全片 / 区间章节 / 自定义）与
  润色 / 翻译页共用 `store.exporter.clip`（走 `setExportClip()` 进统一历史）。
  - 纯函数在 `core/clip_range.py`：`clip_window()`（归一化窗口）、
    `select_cues_in_range()`（首尾重叠 <0.1s 的邻句不算命中）、
    `shift_cues_to_clip()`（`t - start` 并夹进 `[0, duration]`）、
    `shift_chapters_to_clip()`（保留相交的区间标记与内部时刻点，区间**不被时刻点拆开**；
    例：`0:10 章节1` + `22:55 发射点` 裁成 `[10s, 1462s]` → `0:00` / `22:45`）、
    `clip_tag()`（文件名安全标签）。
  - `ExportOptions` 增加 `clip_start` / `clip_end` / `clip_label`（全片 = `0/0`）；
    `plan_export()` 的 `duration`、码率估算、章节表都按**片段时长**计算，`plan.clip`
    回传 `{start, end, duration, label}`；`copy` 模式额外给「仅封装按关键帧切片」的 warning。
  - `run_export()`：字幕、译文、ffmetadata 章节先经上述纯函数搬到片段坐标，再执行
    ffmpeg：`-ss <start>` 放在 `-i` **之前**（重编码 = 帧级精确，输出时间戳从 0 起）
    + `-t <片段时长>`。`burn` / `soft` **不加** `-avoid_negative_ts make_zero`
    （会因 AAC priming 把字幕轨整体推后 3ms）；只有 `copy` 加它，保证关键帧切片后能正常播。
  - **章节必须二次 remux**：ffmpeg 9.0.2 在「mov_text 字幕 + MP4 章节文本轨」同一次封装时
    会写坏章节头（标题重复成末章、首章 `END` 变成「片段时长 − 首章结束」），`ffprobe` /
    播放器都会读到错的时间。所以 `soft` / `copy` 先出片（不带章节），成功后用
    `-i 成片 -i ffmetadata -map 0 -map_chapters 1 -c copy` 再封装一次；`burn` 没有字幕流，
    仍单次封装。二次 remux 是纯复制，不重编码。
  - 文件名：`{stem}{suffix}.{clip_tag}.{分辨率}.{档位}{ext}`，随片 SRT 同标签
    （`{stem}{suffix}.{clip_tag}.srt`），不会覆盖整片成片。
  - 字幕单独导出：`POST /api/cues/export` 接受 `clip_start` / `clip_end` / `clip_label`，
    先按同一规则选中这一段、把原文与译文一起平移，再走 `target_cues` / `bilingual_entries`；
    文件名后缀带 `.章节1-00m10s-24m22s`。范围内没有字幕 → 409。
  - UI：选择 `copy` + 片段时，导出卡片里出现明确说明「按关键帧切片，精切请用烧录/软字幕重编码」。
  - 回归：`tests/test_clip_range.py`、`tests/test_export_clip.py`
    （软字幕 / 仅封装 / 字幕单独导出，全部用 `ffprobe -show_chapters` 与
    `ffmpeg -f srt` 读回真实产物核对时长、章节 8.5s、字幕归零）。
- **字幕样式（2026-11 新增）**：`SubtitleStyle`（字体/字重/字号/描边/阴影/位置/颜色）
  只影响 `burn`；字体以「文件名 + TTC 内 family/style 名」解析（macOS 的 PingFang、
  兰亭黑等位于 AssetsV2 的 hash 目录，禁止写死路径）。内置预设见 `STYLE_PRESETS`；
  `/api/export/styles` 必须返回本机可用性，`/api/export/style-preview` 用与导出
  完全相同的 `_text_layer()` 渲染 PNG（可带真实视频帧与 `zoom` 特写）。
  改样式字段时同步 `desktop/renderer/src/lib/exportTypes.ts` 的 `SubtitleStylePayload`
  （2026-12 从 `api.ts` 抽出：`api.ts` 有行数预算，只许变短）。

#### 3.8.2.4 字体内核与逐字回退（2026-12 Wave 4，问题 4）

**准一真源是 `core/fonts.py`**：字体清单以前在 `core/video_export.py`、`core/ass.py`、
`exportStyleRender.ts` 三处手抄且已漂移；现在 ASS 字体名、CSS 栈、回退链、下拉分组都由
同一个 `FontFamily` 派生。**禁止**在别处维护字体 key 白名单。

- **必须逐字回退**：烧录走 Pillow 单字体，FreeType **不做回退**，`cmap` 里没有的码位直接
  画 `.notdef`（方框叉 ☒）；前端预览靠 Chromium 的 CSS 回退看着正常，症状就是
  「预览没乱码、成片全 ☒」。实测缺字见 `tests/test_fonts.py`。
- **零依赖**：`struct` 读 `ttcf` 头 / `name` 表（typographic family 16/17，英文名优先）/
  `cmap`（Format 4 + 12），按 (路径, 面) 缓存成区间表、`in` 走二分。**不许引入 `fontTools`**
  （不在 `requirements.txt`）。守卫：`tests/test_fonts.py`（与 FreeType `.notdef` 位图对账）。
- **回退链按风格配**：`songti → hiragino-mincho/yumincho`、`yuanti → tsukushi-maru`、
  日式特化字体 → 中文字体；链尾统一挂 `symbol`（Arial Unicode）补 `♪ ♡ 〜` 与极端码位。
- **绘制**：逐字切 Run（空白跟随前一个 Run）；**整行统一基线**（禁止每 Run 各自
  `anchor="mm"`，ascent 不同会上下跳）；**两遍绘制**先描边后填充。折行契约不变。
- **双语独立字体**：`SubtitleStyle.secondary_font`（缺省 `"auto"`，兼容旧配置）= 按主字体
  风格配对日文字体；ASS 的 `Default` / `Secondary` 写各自字体名，中文主行选日式特化字体时
  按 `missing_from_primary()` 换成中文安全字体（老 libass 没有逐字回退）。
- **前端 1:1**：`/api/export/styles` 每款字体带 `css_stack` / `group` / `coverage` /
  `fallback_label`，并用 `secondary_auto` 下发 auto 配对；监看优先用后端 `css_stack`，
  静态表只作离线兜底（`desktop/test/exportStyleRender.test.mjs` 锁对账）。

- 目录：设置里的 `video_export_dir`，空值跟随 `export_dir`；所有路径统一在
  设置页「运行环境」的 `.path-row` 列表中展示/更改。
- **交付页收尾（2026-11-21，界面重构 Step 6）**：底部操作栏只留「开始导出」，
  不再放「为什么在 KikuSub 里导出」这类宣传性说明。
- **无译文轨只提示一次（2026-11-25，Step 4.3 收敛）**：原先字幕文件段与成片「字幕轨」
  段各跟一句 `.trk-hint`（「暂无译文轨，可在 AI 处理 → 翻译生成后导出双语」）——同一件事
  在一屏里说两遍，而且用的是改名前的导航名。现在只有**页头一条** `.track-note`：
  「还没有译文轨：先到「双语翻译」生成并应用一版，这里才能选译文 / 双语。」，
  右侧直接给「去双语翻译」；两段的译文 / 双语按钮照旧置灰，不再各自带一句。
  回归：`tools/shots/verify_settings_ai_fold.mjs`（`hintCount === 1`）。
- **成片预览按监看器做（2026-11-25）**：`.preview-frame` 10px 视窗圆角、近黑底、
  `inset 0 0 0 1px rgba(255,255,255,.08)` 内描边 + `--shadow-video`，与核对台画面
  同一套处理——用户在这里看到的亮度关系要和成片一致，不是「一张图」。
- **导出完成闭环（2026-12-10 改口径）**：完成态不再是一张「整卡铺绿、两个定位按钮、
  多文件只显示第一个」的卡，而是固定 64px 任务条上的两行读数 + 一个定位入口 +
  「文件清单」弹层。详见上文「固定 64px 任务条 + 清单弹层」与 §3.8.2.3。
- 依赖：`Pillow>=10` 必须进 `requirements.txt`；`plan_export` 在缺 Pillow 时
  直接给「改用软字幕」的可读错误。`tests/test_export.py` 覆盖 burn/soft/copy，
  `tests/test_export_pro.py` 覆盖旋转竖屏、9:16 模糊背景、HDR→Rec.709、HEVC、现代码率与三档 CPU 策略。

##### 3.8.2.1 波形色条与时刻点（2026-12-10 修复）

- **`ChapterMark.end === null` 是「时刻点」，不是「画到片尾的章节」**。导出页
  `ExportTrimTimeline` 曾写 `mark.end ?? duration`，每个时刻点都铺一条从自己到片尾
  的灰条盖住真章节，色条因此在时刻点处被切断、之后变灰；DOM 层还生成铺到片尾的
  透明按钮，点「章节三」实际切换的是「后射精点」。
- 展示规则唯一实现：`desktop/renderer/src/lib/chapterStrip.ts::chapterStripItems()`
  - 区间章节的 `end` **只**被「下一个区间章节的起点」夹紧，绝不被自己肚子里的时刻点截断；
  - 时刻点在时间轴上是**零宽标记**（1px 竖线 + 菱形），不参与选中着色；
  - 与容器层 `core/chapters.py::layout_chapters` 的差异是故意的：容器里章节必须有长度
    （时刻点要能被播放器跳转就得占一段 t→下一条标记起点），时间轴上它只是「一个点」。
- 绘制顺序：**先画全部区间，再画全部时刻点**；时刻点热区固定 14px（`POINT_HIT_W`），
  单击跳转而不是切换选中。全片导出时所有章节都算「在范围内」，色条整条是强调色。
- **核对台 `ChapterTrack` 与导出页共用 `chapterStripItems`，禁止各算一套**
  （2026-12-10）：导出页上午改完、核对台仍是 2026-11 的 `mark.end ?? next.start`，
  同一个 bug 只死了一半。现在两处都调 `lib/chapterStrip.ts`。
- **拖拽上限也必须跳过时刻点**：右端抓手的上限是「下一个**区间章节**的起点」
  （`lib/chapterStrip.ts::nextRangeStart`），不是「下一条标记」。只改显示不改拖拽，
  一抓章节右端就会被肚子里的时刻点夹回去（`edgeBounds()` 的 `hi` 小于当前 `end`，
  `applyTime()` 立刻把 `end` 缩回），表现为「一抓就缩」。
- 回归：`desktop/test/chapterStrip.test.mjs`（真实 3 章 + 3 点数据、乱序、重叠、零片长、
  `nextRangeStart` 跳过时刻点）、`tools/shots/verify_review_chapter_strip.mjs`
  （核对台真几何：色条宽度/右端 x/时刻点宽 6px/单击跳转/按下不缩/左右拖的夹取）。

##### 3.8.2.2 右栏排版规范（2026-12-10）

- **348px 检查器里不许把控件挤到第二行**。`InsetRow` 左列 `flex: 1 1 160px`，
  右侧放不下时 `flex-wrap` 会让控件掉到下一行右对齐（「形式」原来就是这样）。
  - 宽控件（三选一、多选一）→ 用「标签在上、控件占满整行」的字段块
    （`ExportModeCards` + `.mode-field`），结构上不可能换行；
  - 窄控件（下拉、开关、两段）→ 给该行加 `nowrap`。
- **分段控件的三段标签字数必须一致**（5/3/3 会让选中块宽度乱跳）；不一致就改用选项卡。
- 选项卡的三张卡**都常驻一行「代价」短语**：选之前能横向比较，切换时高度不变，
  下面的行不会跟着跳。完整说明留在 `title` 与 `ⓘ`（`exportModeHint()` 只做压缩，
  事实来源是 `server/routes_export.py::export_options` 的 `hint`）。
- **分组标题**：`InsetGroup` 加 `rule` 后标题右侧补一条 hairline（`--line-2`），
  解决「标题只有 11.5px 灰字、浮在两块卡片缝里」的拥挤感；组内 6→8px、
  检查器组间距 12→16px。`rule` 默认关闭，只给导出页三组开启。
- **深色舞台上的控件不许用浅色主题皮肤**：舞台卡片头里一律 `--hud-*`，
  `MacButton variant="ghost"`（`--ink-2` 深灰）画在近黑底上对比度约 1.6:1，等于没字；
  需要浅色皮肤的分段控件传 `SegmentedControl tone="hud"`。
- **开关必须有可见的开/关状态**：只写 `aria-pressed` 不写 `class:on` 等于没有反馈
  （「字幕」显隐按钮踩过）；图标名必须在 `Icon.svelte` 里真实存在，否则渲染成空白。

**四条硬规则（2026-12-10，R1–R4，改右栏必守）**

| 规则 | 具体 | 为什么 |
| --- | --- | --- |
| **R1 一切内容离卡片边缘 ≥16px** | 网格、色块、折叠条一律 `padding-left/right: var(--sp-4)`；卡片外的独立按钮（`.advanced-head`）同样 16px | `.preset-grid` 原来只有 `padding: var(--sp-1) 0`，六个预设按钮直接压在卡片圆角上，最右一列被裁掉 |
| **R2 按钮文字必须显式居中** | `.chip` / `.style-preset` / `.mini` / `.tr-btn` 加 `display:inline-flex; align-items:center; justify-content:center; text-align:center; line-height:1` | 不依赖 UA 默认 `text-align`；换字体/换主题也不会偏 |
| **R3 不存在「裸文本」** | 每个文本都有角色：`label`（`--ink`）/ `value`（`--ink-2` + 等宽数字）/ `annotation`（**必须有容器**：`--well` 底 + 4px 圆角 + 6px 内边距）/ `action`（按钮） | `≈ RF 21.6`、`#FFFFFF`、`随画面浮动` 原来都是裸文本；技术读数进 `.meta-pill`，hex 进 `.color-hex`，体积未知时说「未试算」并把解释放 `title` |
| **R4 一行只回答一件事** | `颜色` 拆成「主行 / 描边」两行；`体积` 行只放「值 + 一个按钮」；技术读数进 pill 或 `ⓘ` | 348px 里塞 6 个元素必然挤 |

- 折叠头（`.advanced-head` / `.detail-toggle`）用 `<Icon name="chevron-right">` + `transform: rotate(90deg)`，
  **不用 `▸` 文本字符**：字形基线随字体变，几何中心不稳定。
- 回归：`tools/shots/verify_export_panel_typography.mjs`（R1 网格与标题同基线、
  R2 全部按钮不裁切且文字包围盒居中 `|dx|≤1 / |dy|≤2`、R3 读数在 `.meta-pill` 内且 hex 有底色、
  348px 内无横向溢出元素）。

##### 3.8.2.3 舞台定高（2026-12-10）

病根：**视频区的高度 = 容器剩余高度**，而它下面的每一块（规格卡、警告行、进度卡、完成卡）高度
都会变。只要底部还会「有时有、有时没有」，视频区就一定会跳——用户切「硬字幕 / 仅封装」时看到黑框
上下横跳，就是这个。

目标态把舞台拆成**四条固定带 + 一条弹性带**：

```
左舞台（flex column, overflow:hidden）
  ① 舞台头      28px   [范围胶囊]                [字幕显隐] [回到核对台]
  ② 视频区      flex   ┌────────────────────────┐   ← 唯一弹性
                       │      黑框 / 画面        │
                       └────────────────────────┘
  ③ 走带条      26px   [▶][‹][›] 00:12 / 2:12:45   [I][O][↤][↦][⟳]
  ④ 任务条      64px   四态同高，永远在（§3.8.2）
  ⑤ 波形裁切台  固定   ~158px，不缩
```

硬约束（**后续不许破**）：

1. **② 的兄弟节点一律 `flex: 0 0 <固定值>`**：`.monitor-top` 28 / `.transport-bar` 26 /
   `.stage-status` 64（组件自带）。弹性只留给 ②，所以 ② 的高度只由窗口高度决定，
   **与导出模式、进度、完成状态、警告条数无关**。
2. `.stage-scroll` 是 `overflow: hidden`（原来是 `overflow-y: auto`）：舞台不再整段滚，
   右栏才是滚动区。最小窗 1080×680 实算仍有 ~294px 视频区，够用。
3. **任务条永远存在、永远 64px**：空闲时它显示「输出规格 + 预计体积/耗时」，不是空白。
   这样「没有信息时那块就空开」的问题从结构上消失。
4. `.transport-bar` 是 `flex-wrap: nowrap` + `overflow: hidden`：出现入/出点按钮后
   窄窗会折成两行，那一折就把视频区压矮 26px。低频动作（跳入点 / 跳出点 / 仅播选区）
   一律 22px 图标按钮；「全片」按钮删掉（裁切台头部已有「重置全片」，快捷键 X 仍在）。
5. 窄窗堆叠（`<960px`）时舞台不再定高，必须还原滚动，否则视频会被压成 0。
   最小窗 1080 不触发这个断点，但**别把它删掉**。

验收：切 `burn → soft → copy` 各 3 次、`plan.warnings` 0/1/3 条、完成态，记录
`.viewport-stage` 的 `getBoundingClientRect().height`，**max − min ≤ 1px**；
1080×680 下 `.trim-panel` 与 `.stage-status` 都必须完整在视口内。
脚本：`tools/shots/verify_export_stage_height.mjs`。

##### 3.8.2.4 入 / 出点把手与安全区（2026-12-10）

- **全片态不渲染入/出点把手**：`isFullClip(clip)` 且无 segments 时没有范围可调，
  把手画在 0 与片尾只会被读成「给波形镶了两条边」。已限定范围时保留，视觉减重为
  `2px` 细线 + 顶部 `5px` 圆点（in = `--accent`，out = `--warn`），hover 3px；
  **拖拽热区仍 16px**（手感不变）。多段选区本来就不渲染，保持。
- **「竖屏安全区」参考线不在 1.0 范围**：按钮、参考线、props、样式全部移除。它是为 9:16 社媒
  导出准备的常驻入口，只有竖屏有意义，实际 95% 的时间是灰的，还占着舞台头的位置。若将来做社媒
  导出预设，作为**该预设的附属预览项**带回来，**不要**恢复成舞台头的常驻按钮。

#### 3.8.3 手动代理

- `MediaInfo` 现在带 `video_width/height/bitrate` 与 `proxy_reason`
  （`container` / `codec` / `bitrate`）。`needs_proxy` 在码率 ≥25 Mbps 时也为真，
  但它只是「建议代理」的元数据，**不再触发任何自动任务**。
- **导入不再自动压制（2026-11-15）**：`auto_proxy` 设置已彻底删除（旧
  `settings.json` 里的残留键会被忽略）。能正常出画面的视频——包括高码率 H.264
  （能播但拖动卡）——一律不自动压；用户可在核对台「⋯」里手动「压制代理」。
- **黑屏才提示**：核对台画面中央的提示由 `lib/videoFallback.ts` 判定——
  `<video>` 触发 `error`，或 `container` / `codec` 原因下 2.5s 内仍没解出首帧。
  计时从拿到媒体 / 切换 src 就开始，**不挂在 `loadedmetadata` 上**（容器卡死时
  它可能永远不触发）；首帧（`loadeddata`）一到提示立即收起；`bitrate` 原因
  永不弹提示。提示里主按钮「压制代理」，次按钮「指定监看视频」。
- **画面内不显示进度**：代理任务进行中，黑框中央只保留禁用态的「正在压制…」，
  **不放百分比、不放进度条**；唯一进度显示是顶部工具栏的蓝色 `.proxy-chip`。
  任务失败或取消后按钮随 `job.status` 自动回到可点击的「压制代理」；
  `proxy_ready` 但画面仍失败时只显示「当前监看文件无法播放」（用户可能选了一份坏文件）。
- 代理任务仍走 `/api/jobs` 的 `kind=proxy`。
- **压制默认走多核 CPU，不是 VideoToolbox（2026-11-25 性能修正）**：
  `core.proxy.build_streaming_cmd()` 默认软解 + `libx264 -preset ultrafast -crf 20`。
  2026-11-25 在 M4 Pro 上用同一段 1080p H.264 实测：`-hwaccel videotoolbox` +
  `h264_videotoolbox` 只有 **14.8×**（CPU/GPU 都闲着）；软解 + libx264 ultrafast
  在 `-crf 20` 下约 **48×**（60 秒样本 11.6 s CPU / 1.26 s 墙钟，约吃满 10 核），
  体积 / 画面与旧的 2200k 同档。原因是硬解帧还要下载回系统内存做 480p scale，
  固定功能块在这一档反而不如多核软解。**不要为了「看起来用了硬件」把它改回
  `-hwaccel videotoolbox`**；VideoToolbox 方案仍保留在 `create_proxy()` 的回退链里，
  x264 不可用时会自动尝试。
- **监看画面由用户决定：只记指针，永不复制 / 改写外部文件（2026-11-27 起）**：
  `POST /api/media/{id}/proxy` → `attach_proxy()` → `core.proxy.write_monitor_source()`
  只在 `{output_dir}/monitor/{stem}.{路径指纹}.monitor.json` 写一个 JSON，**不复制、
  不硬链接、不改写**源文件；`DELETE` 只删那个 JSON。安全底线：`web_proxies/` 只放
  软件压的 480p 缓存，退出清理与 `clear_monitor_source()` 都碰不到用户文件；源文件
  被移走时指针**失效但不删除**。`openMedia()` 不再自动起压制任务。
- 画面提示文案不要写成「无法解码」这种绝对结论：`bitrate` 是「能播但拖动卡」，
  `container` / `codec` 用「无法直接播放」。

#### 3.8.3.2 「代理」→「监看画面」（2026-12-12）

「代理」只是实现手段；用户真正控制的是**画面上放什么**。两个正交轴：画面来源
（原片 / 480p 代理 / 自选视频 / 封面图 / 纯音频占位）与解码负担（要不要压）。

- 指针 **v2**：`{version:2, media_path, source, visual, fit, at}`。`read_monitor_meta()` 返回
  `{source, visual, fit}`，`read_monitor_source()` 仍返回 `Path | None`；v1 指针继续可读
  （后缀推断 `visual`、`fit` 缺省 contain）。
- `monitor_kind` 不动：图片 = `external` + `visual=image`，清除逻辑零改动。
  `attach_proxy(..., fit=None)` 接受视频与图片后缀；`[适应|铺满]` 复用同一端点
  （同 `path` 再带 `fit`）。
- `MediaInfo` 新增 `monitor_visual / monitor_fit / monitor_label / cached_proxy_ready /
  cached_proxy_size`；`monitor_label`（原始画面 / 480p 代理 / 自选视频 / 封面图 / 纯音频）
  是唯一真源，前端不再拼第二套词。
- **`proxy_ready` = 「`?proxy=1` 有内容可读」**（图片也算）：所有「能不能播视频」的判定
  必须同时看 `monitor_visual`（`videoFallback.mediaUnplayable()`）。`monitorVisual()` 给出
  `{video, poster}`；Translate / Polish / Reshape / Dual 必须走 `monitorSrc()`。
- 入口收敛：`⋯` 只剩「监看画面」→ `MonitorSourcePanel`（`ModalSheet`，**不用**
  `PopoverControl`：菜单项点下即消失，锚点无处可依）。
- 舞台：有封面图时 `<video>` 留在 DOM（声音靠它）但 `opacity:0`，上叠 `.poster`
  （`z-index:1`，低于 `.caption`(2) 与 `.frame-close`(3)）；纯音频无封面时显示占位层。
  图片模式声音走原片，MKV / HEVC 可能解不出音轨（给提示，不写转码分支）。纯音频不压
  代理；`?proxy=1` 的 MIME 必须含图片。

#### 3.8.2.5 导出体验对标 HandBrake（2026-12-13，E1–E9）

> 来源与执行记录：[2026-12-13-导出体验对标HandBrake](../archive/2026-12-13-导出体验对标HandBrake-调研与待执行建议.md)。
> 这里只留**改之前不知道就会踩**的不变量。

- **进度数学只有一份**：解析 / ETA / 均帧在 `core/export_progress.py`，`video_export.py`
  只负责起进程与读队列。ETA = 10s 滑窗速度 ×0.65 + 累计平均 ×0.35；片头 1.5s 内不给
  ETA；**暂停时长必须从分母扣掉**；按章拆分按整批算总剩余（透传单章会「切章暴涨」）。
- **任务条恒 64px 两行**（§3.8.2.3）：行 1 = 阶段 · 状态 · 目标文件名 | 1 位小数百分比 ·
  `剩 00:31`；行 2 = 进度条 + `fps（均帧）· 倍速 · 已编/总长 · 体积`。禁止换行。
- **Dock 双胶囊**（`desktop/main/dockProgress.cjs` + `lib/dockBadge.ts`）：`enabled` 绑
  `WINDOW_MODE.visible`（无窗口整块 no-op）；终态必须复位图标；`powerSaveBlocker`
  成对释放且只 `prevent-app-suspension`；绘制只由进度事件驱动（**禁止 rAF**）+ 1s 节流。
  通知只在窗口不在前台时发。
- **进度必须真的到 100%**（2026-12-14）：编码段用**浮点** `progress_pct` 并封顶
  `0.995`（写章节时 `0.985`），落盘后 `run_export` 补发 `ratio=1.0 / 100.0 / eta=0`；
  只靠整型 `pct` 会算出 `0.10+0.99×0.89 = 98.11%`。前端 `terminalPatch(done)` 必须同时
  刷 `telemetry.percentFloat=100` 与 `run.etaS=0`。
- **Dock 图标复位三级兜底**（2026-12-14）：打包版 `build/` 不进 bundle，底图按
  `build/icon.png` → `resources/icon.icns` → 渲染层 `dock:begin` 送的 `basePngDataUrl`
  依次尝试，全缺时用空图清覆盖（回落 bundle 图标），**绝不静默跳过**；终态按
  `holdingSource` 判定而非一律读 `exporter.result`（先导出再转写会让 `finish()` 永不调用），
  去重只压通知（`finish({silent})`）。徽标几何：胶囊 `inset=0.025·size`、两枚高
  `0.25·size`、字号 `0.92·胶囊高`、字重 800，宽度超限按 `fitFontSize` 收缩。
- **暂停只对导出**：`CancelToken.pause()` 闸门 → `SIGSTOP`/`SIGCONT`；取消/退出前必须先
  `SIGCONT` 再 terminate。转写不许硬冻。
- **预设**：`export_presets.json` 与转写 `presets.json` 隔离；`builtin:` 不可删/不可原地
  改写；切换预设 = **一步历史**。
- **文件名**：预览与落盘同一实现（`core/export_filename.py`，`plan.planned_filename`）；
  非法字符净化、重名走 `next_available_path`。
- **真实管线**：`result.pipeline.actual_encoder/fallbacks` 必须回显（计划硬编≠真跑硬编）。
- **帧率**：走输出侧 `-r`（`fps=` 滤镜会毁零拷贝）；**改帧率必须自动关零拷贝**。
- **容器**：MKV 才封 `-c:s ass`（保样式），MP4 仍 `mov_text`；显式 MP4 装不下时降级
  MKV + 警告。`container/audio_track/audio_codec` 的默认值必须等于旧行为。

#### 3.8.3.1 媒体 Range（2026-11 修复）

- 当前 Starlette 0.38 的 `FileResponse` **没有 Range 支持**（0.39 才加），直接返回
  `FileResponse` 会让 `<video>` 拖动进度条时重新下载整段。`server/routes_media.py`
  的 `_media_response()` 自己处理单段 Range：206 + `Content-Range`，只读请求区间；
  无效 Range 返回 416；无 Range 才退回 `FileResponse`。**不要**再把 `stream_media`
  改回裸 `FileResponse`。`tests/test_server_api.py` 与 `tests/test_proxy.py` 的
  Range 用例是这条的回归保护。
- **封面缩略图缓存 300 秒**（2026-12-14）：URL 已带 `v=`（有封面 `cover_version`、
  无封面 `{size}-none`），24h 强缓存会让「刚清掉封面」继续显示旧图。
- **批量绑封面 `POST /api/media/cover`**（2026-12-14）：`{paths, cover_path, fit?,
  include_siblings?}`，**不需要先打开工程**（老链路 `/api/media/{id}/proxy` 必须先注册
  `media_id`，导入页的同专辑音频因此永远空白）。`include_siblings` 只带**同目录其它
  音频**（视频不参与），封面非法整体拒绝（`COVER_NOT_IMAGE` / `COVER_NOT_FOUND`）。
  `recent-status` 每项新增 `is_audio` / `cover_path`，前端禁止再按 `isCurrent` 硬编码。

#### 3.8.4 日志清理与复制

- `/api/diagnostics/log/clean` 保持「按保留策略清备份」的语义；新增
  `/api/diagnostics/log/clear` 才**一定释放空间**：通过 handler 的
  `doRollover()` 轮转活动日志，再按 0 天/0 字节删备份，绝不直接 truncate
  正在写的流。主进程的 `main.log` 由 `logs:clear-main` IPC 截断/删备份。
- 设置页文案必须区分两者；`clean` 返回 0 时提示「没有过期备份，可点清空全部」。
- 「复制最近日志」限制 80 行、每行 500 字符；「复制精简诊断」只带最近 8 条问题
  + 20 行日志 + 路径/引擎摘要，并硬截断 24k 字符。**禁止**再把完整 300 行
  日志或 8000 字符 detail 直接塞进剪贴板。
