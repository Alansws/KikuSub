# 并行分章模式（同片多 Agent 锁区并发 SOP）

当同一部影片拆成多个区间章节、由多个 Agent 会话并发校译时，按「**总控派单（Dispatcher）→ 并行执行（Worker）→ 收尾验收（Finisher）**」三阶段执行（单会话非并行模式仍沿用主 `SKILL.md` 常规流程，无需 `--lease`）。

## 一、总控派单会话（Dispatcher）标准 4 步流程

并行开工前由单一总控会话完成，避免各 Worker 重复盘点或把手册抄写 N 遍：

1. **一次盘点现状与排雷**：
   ```bash
   kikusub status --json && kikusub style status --json && kikusub glossary list --json && kikusub uncertain list --status open --json
   ```
   - 核对 `translations[lang]` 的 `missing` / `stale` 区间：只切未译区段，不碰已译且 `stale == 0` 的前段；
   - 若片中存在高频反复出现的称谓、角色代称或专名，派单前先通过 `glossary` 或派单词统一译法约定，避免各章各自为战；
   - 核对 `style status` 的 `active_profile`：若当前激活的是其他特定作品且未绑定本工程，派单词中统一显式指定 `--style-profile default`（**禁止在并行期改动全局 `active_profile`**）；
   - 若存在历史 `open` 黄旗，收进「收尾提示词」由收尾会话统一走通道 B，禁止并行窗口越界处理。

2. **仅对未译区段自动分章**：
   - 执行 `kikusub chapters auto-split --from <起始秒或时间码> [--to <结束>] --parts <N> --json`（可先加 `--dry-run` 预演核对各章条数与 `max_duration_s`，按单会话精听甜点区 **约 10–15 分钟 / 100–170 条** 定 `N`；仅当个别稀疏章明显过长如 >20–25 分钟时按需调大 `--parts` 或单独 `chapters split`；按条数均衡 + 最大静音空档切分，不截断单条字幕）。

3. **打并行开工前基线检查点**（**必须在任何 Worker `claim` 之前执行**，并行期 `checkpoint` 会被 409 硬拒）：
   ```bash
   kikusub checkpoint "并行开工前基线（P1–P<N>，#<起>–#<止>）" --json
   ```

4. **输出精简的 N 条 Worker 派单词 + 1 条收尾提示词**：
   - **Worker 派单词不再重复抄写 SOP 规则**，仅携带最小闭环信息：
     - `project_id`（无 `$GEMINI_WORKSPACE_DIR` 的去沙箱环境每条命令均需显式传 `--project <project_id>`）；
     - 目标章名（如 `P1`）与**精确时间窗**（直接给 `chapters list` 返回的浮点秒 `start`–`end` 或 `HH:MM:SS.mmm`，供 `export-windows` 锚定；勿只给截断到整秒的 `end_tc` 以免漏切章尾残秒）；
     - 显式风格库参数（如 `--style-profile default`）与当前已有专名表（`glossary`）；
     - 注明「先读 `SKILL.md` 与 `references/parallel-chapters.md` 后直接开工」。
   - **收尾提示词**携带：`project_id`、风格库参数、待复核的历史 `open` 黄旗条号，以及下方「三、收尾清单」。

## 二、并行执行窗口（Worker）8 条操作纪律

1. **开工首步认领租约，跳过 `checkpoint`**：
   - 每个并行 Agent 开工第一步执行 `kikusub chapters claim "<章名>" --json` 拿到 `<lease_id>`（TTL 2 小时，只读与写命令自动续期）。
   - 若返回 HTTP 409（`CHAPTER_LEASE_CONFLICT`：章节已被占用、区间重叠或工程有活跃后台任务），**立即停步汇报，禁止擅自换章或强行操作**。
   - **跳过 `SKILL.md §2.2` 开头的 `kikusub checkpoint`**（总控已打基线；并行期调用 `checkpoint` 会被 409 拦截）。

2. **严禁调用全局写命令（409 硬拒清单与租约放行边界）**：
   - 并行期严禁调用 `scope set`、`checkpoint`、`edit`、`merge`、`split`、`delete`、`insert`、`translate edit`、`handoff resolve/delete/clear`、`qa adopt`、`glossary apply`、`uncertain apply`、`clean-punct`、`qa timeline --align`、`export` 以及全局 `style`/`lexicon` 写操作（服务端守卫一律 409 拦截）。
   - **单条修原文替代做法**：译中即使仅发现 1 条原文错字，也禁止调 `kikusub edit`，必须走 `propose polish --chapter "<章名>" --lease <lease_id> --auto-digest --apply` 或 `cues-patch --chapter "<章名>" --lease <lease_id>`。
   - **并行期已放行 `handoff add`（必须当场落盘）**：凡亲耳复听后仍拿不准的原文、人名、称谓或疑似漏句，**必须当场执行** `kikusub handoff add --chapter "<章名>" --lease <lease_id> --tried "multimodal-ear(export-windows)" ... --json` 落盘进软件，严禁只在聊天汇报里口头备注了事（仍禁 `handoff resolve/delete/clear`）。
   - **并行期 QA 销项边界**：`qa adopt` 在并行期仍被 409 拦截（补漏统一走 `cues-patch --chapter "<章名>" --lease <lease_id>`），但 **`qa mark` / `qa skip` / `qa sync` 已按租约章放行**（并行 `mark`/`skip` 必带 `--ids`，仅改本章 `.qa.json` 状态）。

3. **临时文件与听音目录必须按章名隔离（严禁 `/tmp/` 撞车）**：
   - 无独立 `$GEMINI_WORKSPACE_DIR` 时，并行窗口所有临时 JSON 与音频目录**一律收口进 `/tmp/kikusub_<章名>/` 单一目录**：
     - 听音目录：`--out /tmp/kikusub_<章名>`（如 `/tmp/kikusub_P1`）；
     - 提案与补丁文件：`/tmp/kikusub_<章名>/patch.json`、`/tmp/kikusub_<章名>/polish_001_050.json`、`/tmp/kikusub_<章名>/zh_001_050.json`（另含 `gap.json`、`handoff.json` 等，均同目录）。
   - **严禁裸用** `/tmp/patch.json`、`/tmp/polish_001_150.json`、`/tmp/zh_001_060.json` 或共享 `/tmp/kikusub`；清理临时音频时只删本章子目录内的文件，避免误删隔壁章正在试听的切片。

4. **章内命令显式携带 `--chapter "<章名>" --lease <lease_id>`；`export-windows` 按精确时间窗锚定（不传 `--chapter`）**：
   - 支持 `--chapter` 的章内命令（`cues`、`cues-patch`、`clean-fillers`、`prompts render`、`propose polish/translate`、`handoff add`、`qa mark/skip/sync`）统一显式携带 `--chapter "<章名>" --lease <lease_id>`（去沙箱环境同时带 `--project <project_id>`）。
   - **`kikusub export-windows` 不接受 `--chapter` 参数**：必须改传 `--lease <lease_id>`（用于续期）+ `--out /tmp/kikusub_<章名>` + 派单词给出的精确 `--from-time <章起> --to-time <章止>`（用浮点秒或 `HH:MM:SS.mmm`，不越界到相邻章节，也不被整秒 `end_tc` 截断章尾）。
   - `--lease` 支持写在子命令前或子命令后；**不依赖自动落盘**（仅当显式配置独立 `KIKUSUB_LEASE_FILE` 时才会按会话隔离写入）。

5. **全程使用本章 `1..N` 相对序号 + 随窗 `pending_qa` 顺手核销**：
   - 服务端按唯一归属规则 `chapter.start <= cue.start < chapter.end` 动态切片并映射全局槽位；他章的 `merge`/`delete`/`insert` 不会破坏本章的 `1..N` 或 `chapter_digest`。
   - **关键防错位**：`export-windows` 返回的 `windows[].cues[].i` 是**全片全局条号**（且会随他章增删实时漂移），仅作听音对照；提交 `cues-patch`、`clean-fillers`、`prompts render`、`propose polish/translate` 时，**所有条号必须以 `kikusub cues --chapter "<章名>" --lease <lease_id> --no-metrics --json` 返回的章内 `1..N`（按 `id`/时间戳/文本对应）为准**。
   - **随窗核销闭环与跨章 QA 归属**：跨章边界 QA 严格按起点归属前章（`chapter.start <= qa.start < chapter.end`）；只要出现在本章 `export-windows` 返回的 `windows[].pending_qa` 中（即便带 `crosses_window_end: true`），即归属本章负责当场核销，绝不推给下一章。若带 `crosses_window_end: true` 且末窗音频未覆盖其尾段，必要时可用 `kikusub export audio-clip --from <qa.start> --to <qa.end> --format mp3 --out /tmp/kikusub_<章名>/edge.mp3` 复听后再在本章核销（去沙箱环境同样附带 `--project <project_id>`）；真漏句随 `cues-patch` 插入（自动消项），纯喘息/摩擦音攒到每 4–6 分钟写回节点一次批量执行 `kikusub qa mark --ids <id1,id2> --status skipped --resolution not-speech --chapter "<章名>" --lease <lease_id> --json`。
   - **通道 C 兼容说明**：`cues --with-b` 的 `gaps[]` 中带 `clamped: true` / `qa_markable: false` 的跨章缺口仅作只读上下文（原起点属于前一章），本章不得对其 `qa mark`。
   - 本章自身执行 `cues-patch` 改变条数后，必须立即重新执行 `kikusub cues --chapter "<章名>" --lease <lease_id> --no-metrics --json` 刷新章内条号。

6. **动态对齐共享词表与显式风格库（遇冲突不覆盖）**：
   - 每处理一个新窗口前重新执行 `kikusub glossary list --json`。
   - `glossary add` 已升级为并发幂等 upsert；若返回 `status="conflict"` 与 `warning`，**必须沿用已有译名**（新译名已记录进 `conflict_candidates`），待收尾统一裁决；并行期禁跑 `glossary apply`。
   - 每次 `prompts render` 与 `propose translate` 显式透传派单词指定的 `--style-profile`（如 `--style-profile default`），禁止修改全局 `active_profile`。

7. **完工立即清理临时目录、释放租约并停步**：
   - 释放租约前清理本章临时目录：仅当本章使用 `/tmp` 路径时执行 **`rm -rf "/tmp/kikusub_<章名>"`**（先确认目录名就是本章，禁止对空变量或含通配符的路径执行；若使用 `$GEMINI_WORKSPACE_DIR`，仅删本章自己的子目录，勿删整个 workspace）。
   - 本章校译完成即执行 `kikusub chapters release --lease <lease_id> --json` 停步，并简明汇报：完成时间窗与条数、新增专名、以及本章已落盘的 `handoff` 条数。
   - 若某个会话异常卡死需要紧急解锁，可用 `kikusub chapters release --all --json`。

8. **一章一棒 + 完工自检**：
   - 并行模式下**一章即为一棒**，默认一次性完成本章全部精校与翻译并清零本章 `pending_qa` 后释放租约；若极特殊情况需中途交棒，**交棒前必须先将已听过区间的 `pending_qa` 全部核销干净**。
   - 完工释放租约前执行 `kikusub chapters status --chapter "<章名>" --json` 核对 `missing_count == 0`、`stale_count == 0`、`qa_pending == 0`（无需用 `cues` 手算；不存在 `translate status` 子命令）。

### 常用写回 JSON 最小速查（`--chapter` 模式下条号均为本章 `1..N`）

- **`cues-patch --file /tmp/kikusub_<章名>/patch.json`**：
  ```json
  {"ops":[{"op":"merge","indices":[1,2],"text":"..."},{"op":"delete","indices":[3]},{"op":"insert","start":12.3,"end":14.5,"text":"..."}]}
  ```
- **`propose polish/translate --auto-digest --file /tmp/kikusub_<章名>/prop.json`**（顶层键名是 `items`，**非 `edits`**）：
  ```json
  {"items":[{"i":1,"after":"..."}]}
  ```

### 通道 C（无音频纯文本 Harness 兜底）

- **触发时机**：Antigravity / Gemini 额度耗尽、触发内容策略停步，或用户主动指定 DeepSeek Harness 等纯文本代理接管全部或剩余章节。
- **Dispatcher 派发差异要点**：
  - 派单词须显式声明「你是通道 C 纯文本 Worker，无多模态听音能力，先读 `references/text-triage-fallback.md` 的「并行分章模式」小节」；
  - **跳过 `export-windows`**，改用 `cues --chapter --lease --with-b --no-metrics`（每页 50 条，跨章 `coverage` 缺口已自动夹取）+ `probe` + 只读 `rescue` / 只读 `retry`（按需 `--separate to_asr` / `--whole-clip` / `--threshold`，禁 `--adopt`/`--apply`）+ `cues-patch` + `translate-gap --chapter --lease`（修补 `style_warnings`）+ `handoff add --skip-ear` 闭环；
  - 若未收到显式通道 C 声明，但首次读取 `.mp3` 即报 `binary file` / `FS_NOT_TEXT`，严禁拷贝或转 `.wav` 重试，立刻转入本节通道 C 流程；
  - 认领租约、临时文件统一写入 `/tmp/kikusub_<章名>/`、词表对齐与释放租约流程与通道 A 完全一致。

## 三、全部租约释放后的收尾清单（单会话执行）

1. `kikusub chapters leases --json` 确认活跃租约为 `0`；
2. 裁决词表 `conflict_candidates` 冲突候选，必要时跑 `kikusub glossary scan --json && kikusub glossary apply --json`；
3. `kikusub handoff list --json` 核验并行期已当场登记的交接项；复核并行前遗留的 `open` 黄旗（`kikusub uncertain list --status open --with-context 10 --include-rules --json` → 通道 B）；
4. 复查各章节交界处前后 `±3` 条字幕衔接；
5. 全片执行 `kikusub clean-punct --tracks both --apply --json` → `kikusub qa timeline --align --json` → `kikusub qa final --json`。
