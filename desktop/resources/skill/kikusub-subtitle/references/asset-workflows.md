# KikuSub 资产沉淀与官方台本工作流 SOP

本文件沉淀 5 条可直接执行的标准流程（Standard 与 Sensitive 模式均适用；`sensitive` 模式下禁止在命令行明文传入词条/台本/标签，统一走 `--file` 与 `--out`）。

> **全局资产写前快照硬规则**：在执行任何批量或破坏性资产修改（`lexicon merge / batch-delete / tags rename / delete / update`、`style delete / batch-delete / profile delete / import`、`prompts update / delete`、`glossary global set`）之前，**必须先执行**手动检查点：
> ```bash
> kikusub backup create --domain <lexicon|style|prompts|glossary_global|all> --label "<原因>" --json
> ```
> 交付汇报中必须附上本次返回的 `snapshot_id` 及一键回滚命令 `kikusub backup restore <domain> <snapshot_id> --yes`（恢复前会自动打 `pre_restore` 备份，可逆撤回）。

---

## 1. 个人词库深度整理（6 步标准治理闭环）

1. **写前快照**：记录 `snapshot_id` 供一键回滚：
   ```bash
   kikusub backup create --domain lexicon --label "<原因>" --json
   ```
2. **全库体检与导出**：一步看齐缺释义 / 缺罗马音 / 残余 `【标签】` / 单边脏关联 / 悬空备注 / 不对称备注 / 满 12 条上限 / 近形重复 / 孤儿音频：
   ```bash
   kikusub lexicon audit --json
   kikusub lexicon export --out /tmp/lexicon.json --json
   ```
3. **内容纠错与补全**：先 `--dry-run` 预览 `changed_fields` 后再实写；`updates.json` 只放 `id` 和本次要改的内容字段，**严禁**包含 `parent_id` / `related_ids` / `relation_notes`（CLI 会硬拦截）：
   ```bash
   kikusub lexicon update --file /tmp/updates.json --dry-run --json
   kikusub lexicon update --file /tmp/updates.json --json
   kikusub lexicon backfill-romaji --json
   kikusub lexicon tags migrate-brackets --json
   kikusub lexicon tags rename --from "<旧>" --to "<新>" --json
   ```
4. **重复卡合并**：先 `--dry-run` 检查合并后是否超过 12 条关联上限并预警截断，再实写合并：
   ```bash
   kikusub lexicon merge <keep_id> <drop_id...> --dry-run --json
   kikusub lexicon merge <keep_id> <drop_id...> --json
   ```
5. **原子建立词族与自由关联**：构造 `/tmp/relations.json`（数组或 `{"ops": [...]}`），先 `--dry-run` 校验无环与上限，再单次落盘 + 单步进撤销栈：
   ```bash
   kikusub lexicon family link --file /tmp/relations.json --dry-run --json
   kikusub lexicon family link --file /tmp/relations.json --label "<撤销标签>" --json
   ```
   - **`parent`**：严格用于词根/母词 → 衍生语块的树状派生（如 `耳元で` → `耳元で囁く`）；
   - **`related` + 可选自由 `note`（≤80 字，无固定分类模板）**：双向横向关联（近义、反义、语境对比、易混辨析、搭配组合等均用自然中文短句直接写进 `note`）；省略 `note` 保留旧说明，传 `""` 清空说明；
   - **硬上限**：每张卡最多 **12 条** `related_ids`，优先建立高价值、学习辨析意义强的直接关联，避免无节制全连接。
6. **收尾复检与音频卫生**：有孤儿切片时按需回收，复跑体检确认 `integrity.healthy == true`，交付汇报附 `snapshot_id` 与回滚命令：
   ```bash
   kikusub lexicon audio stats --json
   kikusub lexicon audio sweep --json
   kikusub lexicon audit --json
   ```

> 说明：`lexicon batch-tag` 仅支持 `--mode add|remove`；若要整组覆盖 `tags`，请改用 `kikusub lexicon update --file <json>`；修改关系一律走 `kikusub lexicon family link --file <json>`。

---

## 2. 双语字幕高频词块提炼 → 仿个人风格入库 + 原声切条

1. **抽样学风格**：`kikusub lexicon export --out /tmp/lexicon.json --json`，抽读 10–20 张现有卡片（**必须展开检查 `examples[]` 内部结构**），对齐字段粒度、`kind` 与标签规范。
2. **提炼高频词块**：用 `kikusub cues --with-translation --no-metrics --json` 一步双语直读，筛选有复用价值的日语词块 / 误听 / 专名，写入 `/tmp/new_cards.json`。从当前影片提炼的卡片，`examples[0]` **必须填齐 `source`（`<片名无扩展名> HH:MM:SS`，决定 GUI 影片分组）、`cue_start`、`cue_end`**，禁止留空导致卡片孤立在「全部影片」中。
3. **预览校验与去重**：
   ```bash
   kikusub lexicon add --file /tmp/new_cards.json --dry-run --json
   ```
4. **实写并强制批量切原声（两步绑定，缺一不可）**：
   ```bash
   kikusub lexicon add --file /tmp/new_cards.json --json
   kikusub lexicon capture-clip --file /tmp/clips.json --json
   ```
   `lexicon add` 完成后**必须紧跟 `capture-clip`**，直接从 `added[].id`（敏感模式为 `added_ids[]`）构造 `/tmp/clips.json`（`[{"card_id": "<id>", "cue": 12, "example_index": 0}]` 或 `[{"card_id": "<id>", "start": 10.5, "end": 13.2}]`），无损回写 `examples[].audio_clip`（若 `source`/`cue_start`/`cue_end` 缺失，CLI 亦会自动按当前媒体补齐）。

---

## 3. 多块译文风格融合 → 翻译 V3 提示词写回

```bash
# 1) 多分组联合导出为单一 JSON（仅支持 --format json）
kikusub style export --profiles p1,p2,p3 --out /tmp/merged-style.json --json

# 2) 在上下文中去重归纳冲突规则与正反例，写为 v3.txt（必须保留 {{SRT}}）

# 3) 写前占位符校验（dry-run 不落库）
kikusub prompts create --name "<V3名>" --category translate --file /tmp/v3.txt --dry-run --json

# 4) 校验通过后实写并按需切换
kikusub prompts create --name "<V3名>" --category translate --file /tmp/v3.txt --json
kikusub prompts select <template_id> --category translate --json
```

风格库批量整理辅助命令（`batch-move` 同时支持 `sty_*` 风格样本与 `tp_*` 译法偏好一次性混传移动/复制）：

```bash
kikusub style status --profile <id|name|active> --json
kikusub style add --file /tmp/single_or_array.json --profile p1 --json
kikusub style update <sty_id> --good-zh "更自然的译文" --reason "口语化" --json
kikusub style term-pref add --jp "お兄ちゃん" --prefer "哥哥" --profile p1 --json
kikusub style term-pref add --file /tmp/term_prefs.json --profile p1 --json
kikusub style import --file /tmp/rows.json --profile p1 --json
kikusub style batch-move --ids <sty_...|tp_...> --to p2 [--copy] --json
kikusub style batch-pin --ids <id...> [--unpin] --json
```

> 注：`style status --profile` 同时过滤 `examples` 与 `term_prefs`；`style add --file` 自动兼容单条对象与批量数组；`style term-pref add` 默认仅回显精简 `item + stats + history`（传 `--full` 返回全表），传 `--file` 时原子批量写入仅占 1 步历史且支持敏感模式（脱敏只回 `ids[]`）。

---

## 4. 官方台本清洗 → 强制对齐 → 残差复核

```bash
# 1) 解析清洗官方台本（默认去掉括号动作、音效、说话人与分隔线）
kikusub script parse --file /path/to/official.txt --out /tmp/cleaned.txt --json

# 2) 按语种指定引擎执行强制对齐（日语优先 qwen；已有较完整初转写时可加 --reuse-cues 复用骨架）
kikusub script align --file /tmp/cleaned.txt --engine qwen --preset dlsite --json

# 3) 对齐后微间隙贴齐与残差闭环（核对 unmatched / extra_speech 配对项，按需补录或销项）
kikusub qa timeline --align --json
kikusub qa list --json
# 确认无台词的纯呼吸/噪声残差可销项：
kikusub qa mark --ids <id> --status skipped --resolution not-speech --json

# 4) 若 qa timeline 仍有 flash / cps 等告警，抽听对应片段微调边界，确认后终检
kikusub qa final --json
```

> 可选清洗保留参数：`--keep-brackets`、`--keep-sfx`、`--keep-speakers`、`--keep-separators`；`align` 另支持 `--reuse-cues` / `--separate` / `--max-chunk`。

---

## 5. 译文风格收割纪律（源句一致性）

```bash
kikusub style candidates --profile "<id>" --json
```

- 服务端会记录 `ai_initial_base`（AI 初译生成时的日语原文快照）。
- 日语原文发生实质修改，或经历了 `split` / `merge` 的句子，会被自动跳过并计入 `skipped_source_changed`（不污染 `with_ai` / `pass_rate`）。
- 仅修改标点 / 空白的句子仍保留有效初译候选。
- **纪律**：不要强行把被跳过的旧 AI 初译手工塞进译文风格的 `bad_zh`。
- **孤岛条目全量回填（4 步硬规则）**：每次整理或扩充某风格分组（profile）时，按顺序执行：
  1. `kikusub backup create --domain style --label "<按本次整理对象与目的自拟原因>" --json`
  2. `kikusub style audit --profile "<id>" --json`（检出 `orphan_examples` / `duplicate_clusters` / `banned_pref_conflicts` / `duplicate_term_pref_groups` / `pinned_quota`）
  3. `kikusub style update --file /tmp/style_patch.json --dry-run --json`（预检变更字段与唯一键冲突）
  4. `kikusub style update --file /tmp/style_patch.json --label "<原因>" --json`（原子批量回填，仅占 1 步历史）
- **质检与复利闭环**：译后可运行 `kikusub style lint --profile "<id>" --json`（或 `--file F`）体检违禁词/避用词/句中省略号/长行；结算收尾时用 `kikusub style film-metrics --total-cues N --accepted M --profile "<id>" --json` 记录初译通过率。
- **敏感模式禁词增量**：通过 `kikusub style profiles update --id "<id>" --banned-zh-file /tmp/banned.json --json`（文件内容为 `{"add": [...], "remove": [...]}`）做增量增删，不在命令行与输出中泄露任何明文禁词。
- **写入前必先展示清单并确认（硬门禁）**：完成候选筛选与风格提炼后、执行任何写盘命令（`style import` / `style add` / `style term-pref add`）前，**必须先停下来向用户展示拟新增的样本与译法偏好清单并确认目标分组**（即使对方已提前指定分组名，仍须先过目清单确认取舍，除非用户明确授权「直接写入无需过目」）；用户确认后再执行 `kikusub backup create --domain style` 并落盘。

---

## 6. 多轨整包入库与分轨接力

- 盘点目录优先选正片（有 SE 版，严禁读封面图）：
  ```bash
  kikusub collection create --name "<作品名>" --root-dir "<正片目录>" \
    --new-style-profile "<作品名>" --inherit-default <track1> <track2> ... --json
  ```
- 按序锁定 `project_id`（`project pin` / `--project`），每次串行精修 1–2 轨即汇报等确认；同目录自动共享 `glossary` 与 `style_profile`。
- 目录内 `台本(仮).pdf` / 简介 / 角色表仅作专名提取与上下文消歧参考，严禁走 `script align`。

---

## 7. 封面 + 发光硬字幕视频导出与试看验收

仅在用户确认封装方式（`burn/soft/copy`）与字幕轨（`both/target/source`）后执行（推荐内置 `neon-glow` 预设，不绕道外部 ffmpeg）：

```bash
kikusub export video --project <pid> --mode burn --track target --lang zh-Hans \
  --resolution 1080p --codec h264 --style-preset neon-glow --out-dir ~/Downloads --no-srt --json
# 自定义发光配色可叠加：
# --style-json '{"glow":true,"glow_color":"#CC22C8","glow_radius":1.0,"fill":"#FFF5FC","outline_color":"#B91AB5"}'
```

- 若用户对字幕颜色/风格有主观偏好，先加 `--from 00:00 --to 01:30` 导出 1–2 分钟单轨试看短片供验收；
- 最终全轨导出完成后，自动清理旧版全片与临时试看片段，保持下载目录整洁。
