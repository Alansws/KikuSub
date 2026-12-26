# 并行分章模式（同片多 Agent 锁区并发 SOP）

当同一部影片拆成多个区间章节、由多个 Agent 会话并发校译时，严格遵守以下 7 条纪律（单会话非并行模式仍沿用主 `SKILL.md` 常规流程，无需 `--lease`）。

## 7 条操作纪律

1. **派单前自动分章，开工首步认领租约**：
   - 派单会话执行 `kikusub chapters auto-split --parts <N> --json`（按条数均衡 + 最大静音空档切分，不截断单条字幕）。
   - 每个并行 Agent 开工第一步执行 `kikusub chapters claim "<章名>" --json` 拿到 `<lease_id>`（TTL 2 小时，只读与写命令自动续期）。
   - 若返回 HTTP 409（`CHAPTER_LEASE_CONFLICT`：章节已被占用、区间重叠或工程有活跃后台任务），**立即停步汇报，禁止擅自换章或强行操作**。

2. **严禁调用 `kikusub scope set`**：并行期全局作用域写操作会被服务端 409 拦截。

3. **后续所有命令统一显式携带 `--chapter "<章名>" --lease <lease_id>`**：
   - 包括只读命令（`cues`、`prompts render`、`export-windows` 等）与写入命令（`cues-patch`、`clean-fillers`、`propose polish/translate --apply`）。
   - `--lease` 支持写在子命令前或子命令后；**不依赖自动落盘**（仅当显式配置独立 `KIKUSUB_LEASE_FILE` 时才会按会话隔离写入）。

4. **全程使用本章 `1..N` 相对序号**：
   - 服务端按唯一归属规则 `chapter.start <= cue.start < chapter.end` 动态切片并映射全局槽位。
   - 其他章的 `merge`/`delete`/`insert` 不会破坏本章的 `1..N` 或 `chapter_digest`；但本章自身执行 `cues-patch` 改变条数后，必须重新执行 `kikusub cues --chapter "<章名>" --lease <lease_id> --json` 刷新条号。

5. **动态对齐共享词表（遇冲突不覆盖）**：
   - 每处理一个新窗口前重新执行 `kikusub glossary list --json`。
   - `glossary add` 已升级为并发幂等 upsert；若返回 `status="conflict"` 与 `warning`，**必须沿用已有译名**（新译名已记录进 `conflict_candidates`），待收尾统一裁决。

6. **完工立即释放租约并停步**：
   - 本章校译完成即执行 `kikusub chapters release --lease <lease_id> --json` 停步。
   - **禁止**在并行期内跑全片 `clean-punct`、`qa timeline`、`qa final` 或导出。
   - 若某个会话异常卡死需要紧急解锁，可用 `kikusub chapters release --all --json`。

7. **全部租约释放后的收尾清单（单会话执行）**：
   - `kikusub chapters leases --json` 确认活跃租约为 `0`；
   - 裁决词表 `conflict_candidates` 冲突候选；
   - 复查各章节交界处前后 `±3` 条字幕衔接；
   - 全片 `clean-punct --tracks both --apply --json` → `qa timeline --align --json` → `qa final --json`。
