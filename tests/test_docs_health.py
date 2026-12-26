"""文档健康检查（2026-11-13 起）。

方法论里那句"**错误的文档比没有文档更可怕**"是这组用例的全部理由：AI 读到过期文档又不去核对
代码，会把错误当标准去实现新功能，而且人很难发现。2026-11-13 之前这件事只能靠人记得——当天的
排查就发现一份 1087 行的方案文档状态写着"待执行"、引用了已删除的 `static/`、行号也对不上。

这里把四件**机械可判**的事冻住：

1. **链接可解析**：所有 md 相对链接都指向存在的文件（排除构建产物与外部资产目录）；
2. **索引引用的路径存在**：`AGENTS.md` 与 `docs/README.md` 里用反引号写的仓库路径必须真实存在
   （这两个文件是入口，写错的代价最大）；
3. **索引完整**：`docs/` 下的文档都得能在 `docs/README.md` 里找到（否则等于不存在）；
4. **归档件有禁令标注**：`docs/archive/*.md` 必须写明「禁止照它改代码」。

不可机械判的部分（陈述是否还成立、数字是否过时）仍然要人/AI 定期巡检，写进 `docs/backlog.md`。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
DOCS = REPO_ROOT / "docs"
README = DOCS / "README.md"
AGENTS = REPO_ROOT / "AGENTS.md"

# 构建产物、依赖、模型权重、外部设计资产：里面的 md 与路径不归本仓库管
SKIP_DIRS = {
    "build",
    "node_modules",
    ".venv",
    ".oil-ui",
    ".git",
    "dist",
    ".pytest-tmp",
    "__pycache__",
    "models",
}

# 反引号路径的白名单顶层目录：只检查"像仓库内路径"的东西，避免把 `foo.md` 这类泛称误判
PATH_ROOTS = ("core/", "server/", "desktop/", "docs/", "tests/", "tools/", ".github/")
FILE_EXT = (".py", ".cjs", ".ts", ".svelte", ".md", ".sh", ".json", ".css", ".png", ".yml", ".yaml")


def _md_files() -> list[Path]:
    out = []
    for path in REPO_ROOT.rglob("*.md"):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        out.append(path)
    return out


def _strip_frontmatter(text: str) -> str:
    """笔记工具会往 md 里写 created/updated，解析前先剥掉。"""
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            return text[end + 5 :]
    return text


def _strip_fenced_code_blocks(text: str) -> str:
    """剥掉围栏代码块（含列表内缩进围栏），避免把代码里的正则如 `[：:](?!//)` 误判成链接。"""
    return re.sub(r"^[ \t]*```[^\n]*\n[\s\S]*?^[ \t]*```[ \t]*$", "", text, flags=re.MULTILINE)


def test_markdown_links_resolve():
    """所有 md 相对链接都指向存在的文件。"""
    broken: list[str] = []
    for path in _md_files():
        text = _strip_fenced_code_blocks(_strip_frontmatter(path.read_text(encoding="utf-8")))
        for match in re.finditer(r"\[[^\]]*\]\(([^)#\s]+)\)", text):
            target = match.group(1)
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            resolved = (path.parent / target).resolve()
            if not DOCS.exists() and resolved.is_relative_to(DOCS.resolve()):
                continue
            if not resolved.exists():
                broken.append(f"{path.relative_to(REPO_ROOT)}: {target}")

    assert broken == [], "存在失效的 md 链接（改文件名/挪目录后忘了同步）：\n" + "\n".join(broken)


def _checked_docs() -> list[Path]:
    """参与路径对账的文档：入口文件 + 现行契约 + 流程文档。

    `archive/` 刻意排除——归档件允许过期，它只需要有「禁止照它改代码」的标注。
    """
    docs = [AGENTS, README]
    docs += sorted((DOCS / "contracts").glob("*.md"))
    docs += sorted((DOCS / "contracts" / "review").glob("*.md"))
    docs += [DOCS / name for name in ("release.md", "review.md", "backlog.md")]
    docs += sorted((DOCS / "templates").glob("*.md"))
    return [p for p in docs if p.exists()]


def _strip_line_suffix(path: str) -> str:
    """`server/app.py:170-177` → `server/app.py`：文档里带行号引用是正常写法。"""
    return re.sub(r":\d+(?:-\d+)?$", "", path)


def test_docs_point_at_real_paths():
    """文档里反引号写的仓库路径必须真的存在。

    这条直接对应"错误的文档比没有文档更可怕"：2026-11-13 归档的那份方案文档里写着
    `server/app.py:170-177`（实际在 198-211）和 `static/reviewer.js`（目录早已删除）。
    AI 照它改代码就会落在不存在的位置上。

    只查"像仓库内路径"的反引号内容：以已知顶层目录开头、以已知扩展名结尾。
    带 glob、占位符、行号后缀的写法按规则处理，避免误判。
    """
    broken: list[str] = []
    for path in _checked_docs():
        text = _strip_frontmatter(path.read_text(encoding="utf-8"))
        for match in re.finditer(r"`([^`\n]+)`", text):
            raw = _strip_line_suffix(match.group(1).strip())
            if not raw.startswith(PATH_ROOTS):
                continue
            if not raw.endswith(FILE_EXT):
                continue
            # glob / 占位符 / 说明性写法不校验
            if any(ch in raw for ch in "*<>{}…（）： "):
                continue
            if raw.startswith("docs/") and not DOCS.exists():
                continue
            if not (REPO_ROOT / raw).exists():
                broken.append(f"{path.relative_to(REPO_ROOT)}: `{raw}`")

    assert broken == [], "文档引用了不存在的路径（文档是路由，路由写错比没有路由更致命）：\n" + "\n".join(
        sorted(set(broken))
    )


def test_every_doc_is_indexed():
    """`docs/` 下的文档都要能在 `docs/README.md` 里找到入口。

    不做这条，文档会一直长——包括已经没人看的。`archive/` 与 `sprints/` 例外：
    前者由历史记录表统一收录，后者是轮次记录（README 里按目录收录）。
    """
    if not DOCS.exists():
        pytest.skip("docs/ 仅本地保留，不随仓库分发")
    readme = README.read_text(encoding="utf-8")
    missing: list[str] = []

    for path in sorted(DOCS.rglob("*.md")):
        rel = path.relative_to(DOCS)
        if rel.parts[0] in {"archive", "sprints"}:
            continue
        if path == README:
            continue
        # 命中文件名或相对 docs 的路径都算登记过
        if path.name in readme or str(rel).replace("\\", "/") in readme:
            continue
        missing.append(str(rel).replace("\\", "/"))

    assert missing == [], (
        "这些文档没有在 docs/README.md 里登记（没人找得到 = 不存在）：\n"
        + "\n".join(missing)
        + "\n\n登记到「现行文档」「审计与排查」或「历史记录」三张表的对应位置。"
    )


def test_archived_docs_are_marked_forbidden():
    """归档件必须有「禁止照它改代码」的标注，且文件名能被一眼认出是归档。"""
    if not DOCS.exists():
        pytest.skip("docs/ 仅本地保留，不随仓库分发")
    offenders: list[str] = []
    for path in sorted((DOCS / "archive").glob("*.md")):
        text = _strip_frontmatter(path.read_text(encoding="utf-8"))
        if "禁止照它改代码" not in text:
            offenders.append(path.name)

    assert offenders == [], (
        "这些归档件没有标注「禁止照它改代码」——AI 会把它当成现行标准：\n" + "\n".join(offenders)
    )


def test_current_docs_section_does_not_point_into_archive():
    """`docs/README.md` 的「现行文档 / 审计」区不能指向 `archive/`。

    2026-11-13 的问题正是这个：一份已过期的方案文档被列在「现行文档」第一条。
    """
    if not DOCS.exists():
        pytest.skip("docs/ 仅本地保留，不随仓库分发")
    text = README.read_text(encoding="utf-8")
    history_at = text.find("## 历史记录")
    assert history_at != -1, "docs/README.md 的「## 历史记录」章节被改名或删掉了"
    current_part = text[:history_at]

    leaks = [
        line.strip()
        for line in current_part.splitlines()
        if "archive/" in line
    ]
    assert leaks == [], "「现行文档」区里出现了归档路径：\n" + "\n".join(leaks)


def test_agents_md_stays_an_index():
    """`AGENTS.md` 必须保持"索引"体量：每会话都要读，胖了就是每次多烧一截上下文。

    2026-11-13 之前它是 65KB（≈1.7 万 token）。拆成索引 + 分域契约后约 15KB；
    2026-12-11 阶段 e 进一步压到约 14.3 KB。上限跟着实测值走，只许下调——
    涨回去说明又有细节被塞回来了，该拆到 `docs/contracts/`。
    """
    text = AGENTS.read_text(encoding="utf-8")
    size = len(text.encode("utf-8"))
    assert size < 14_400, (
        f"AGENTS.md 已经 {size} 字节（上限 14400）。细节搬去 docs/contracts/，这里只留红线与索引。\n"
        "2026-12-11 阶段 e 把它从 19994 压到约 14.3 KB（目录表按域压成 8 行、验证时机去重、"
        "发版节交给 release.md）；上限跟着下调，涨回去就先想清楚哪段该变成测试。"
    )


# ---------------------------------------------------------------- 体积上限（2026-12-11 阶段 e / G6）
#
# 为什么需要第二条体积规则：`test_agents_md_stays_an_index` 只管入口那一页，于是
# `docs/contracts/review-console.md` 一路长到 194 KB / 46k token——改成核对台功能时
# 光读文档就吃掉半次任务的上下文，而 AI 读到一半之后对早期规则的遵循度会下降
# （engineering-practice §3.2 的原话）。阶段 e 做了一轮实质压缩，这里把结果**冻住**：
# 只许继续往下走，涨回去要在这份文件里写清理由。
#
# 数值口径：`len(text.encode("utf-8"))`，与 AGENTS.md 那条一致。

# 维护方式：每压完一份就把它的实测值（+少量余量）登记进来，只许下调。
# 例外（唯一一次上调，2026-12-12）：review-console §0 新增第 11 条「试听重复触发必须重播 /
# `play.playing` 只是镜像」——两条用户报障换来的不可退让事实，压到 0.5 KB 后仍差 501 字节；
# 再压就得删旧条文，代价比这 0.6 KB 大。实测 162_501，登记 162_600。
DOC_SIZE_BUDGET = {
    "AGENTS.md": 14_400,
    # 2026-12-16（Stage 4D/4E）：§3.4 增第 14 条 AI 工作台与双引擎、第 15 条个人词库工具条/卡片/复习规范。
    # 2026-12-16（Stage 5）：§3.4 增第 16 条核对台工作台（368px / 质检单行 Chips / 章节收拢 / 走带三组 / 表格合并列），
    #   实测 21_558，登记 21_650（+约 90 字节余量）。
    # 2026-12-16（478e39f）：增补控件 / 输入框 / 提示文案反模式规则，实测 22_966，登记 23_100。
    # 2026-12-17：增补第 22–24 条红线（窄列禁塞 ≥3 档分段控件 / ModalSheet 禁叠水平 padding / 滚动容器禁挂 mask-image），实测 23_769，登记 23_900。
    # 2026-12-26（议题一）：§1.2 新增防反弹条款 #25/#26/#27 及 §3.4/§4/§5 同步译制规范结构；
    #   实测 24_679，按实测值 + 约 120 字节余量登记。
    # 2026-12-26（议题四 + 5581b95 v2.2）：新增 §3.4 #14 与全局控件一致性规范，实测 29_581，登记 29_700。
    # 2026-12-26（v3.0 宪法瘦身）：合并 31 条碎片禁令为 5 条第一性原理 + 16 条精简反模式，剥离逐页流水账，
    #   实测 23_811，下调锁定至 24_000。
    "DESIGN.md": 24_000,
    "tools/shots/README.md": 16_000,
    # 2026-12-13（Q1-S1/S3）：词表升 v2 实体卡，两条通道口径必须落在契约里——
    #   `review-console` 加一行「抽屉是非模态布局列、打开即让宽」的三库边界，
    #   `ai-proposal` 加 §3.6「asr 只送 canonical / translate 带别名 / polish 禁中文」
    #   的通道表。两条都是「改这三条通道前不知道就会踩」的（v1 正是把中文写进日语轨
    #   才毁稿），压不进测试名里。已按该节口径再压到极限：实测 162_658 / 68_439，
    #   登记值 + 约 100 字节余量。
    # 2026-12-13（Q3-S1/S3）：review-console §0 新增第 12 条 Audio-First 播放红线
    #   （回前台/纯音频/封面/关画面/失焦禁写 currentTime 与 load()、播放期关后台节流、
    #   {@attach bindVideo} 整体 untrack）及 §8 作废旧微 seek 决定，均为真实生产事故
    #   换来的不可退让不变量，压不进测试名。实测 163_610，登记 163_700（+90 字节余量）。
    # 2026-12-14（删句步进 / 风格库 T2–T5）：新增两条——①「删一句后按 ↓ 必须落到顶上来的
    #   下一句」（旧实现把 selected 设成下一句却不 seek，↓ 又走 selected+1，固定跳过一句）；
    #   ② 风格库四条不可退让（分组严格隔离 / 收割全量且一次写盘 / 复制与粘贴互逆 /
    #   撤销栈独立于 Session.history）。四条都是「改这块之前不知道就会踩」的口径，
    #   压不进测试名（测试只锁行为，锁不住「为什么不能并进 Session.history」）。
    #   已压到 1–3 行一条；实测 165_551，登记值 + 约 150 字节余量。
    # 2026-12-14（T4 契约拆分）：§1–§5 拆到 `contracts/review/` 五份子契约，
    #   索引只保留 §0 不可退让事实表 + §6–§8。实测索引 11_492、子契约见下；
    #   总字节不变（零丢失），单份读取成本从 ~50k tokens 降到 ~3k–8k。
    "docs/contracts/review-console.md": 11_600,
    # 2026-12-22：补录疑难句 v2 / 音频片段导出 / 校对断点契约后实测 58_892，登记 59_000（+约 100 字节余量）。
    "docs/contracts/review/playback-timeline.md": 59_000,
    "docs/contracts/review/editing-history.md": 44_650,
    # 2026-12-16（Stage 5）：新增 §3.4.31 核对台视觉收口契约（单行筛选 / 章节收拢 / 试听 Split Button /
    #   三版对照层级 / 走带三组 / 表格合并列 / 顺带修复的刷新循环与撤销竞态），实测 32_120，登记 32_200。
    "docs/contracts/review/qa-and-assist.md": 32_200,
    # 2026-12-16（Stage 5）：§3.4.12 外壳补检查器 368px 与右栏两层口径，实测 18_022，登记 18_100。
    "docs/contracts/review/shell-and-theme.md": 18_100,
    # 2026-12-15（词库深度重构 P0–P5 收官）：补充 §3.4.33a 不可退让口径（多例句保真、50 步独立撤销栈、
    #   详情抽屉禁复用全局 .field、词族防环、SRS 同公式、0600 Opus 切片与 7 天孤儿宽限期、单文件 HTML
    #   XSS 转义与 kikusub_review_sync 幂等回导），实测 11_228，登记 11_400。
    "docs/contracts/review/lexicon-and-style.md": 11_800,
    # 2026-12-16（Stage 4D）：§3.7.3.1 与 §3.7.12 补双引擎徽标 / 三段工具栏 / 行内轻提示 / 表头三态全选，
    #   实测 69_379，登记 69_500（+约 120 字节余量）。
    # 2026-12-26（议题四）：同步 AI 工作流与提案生命周期契约，实测 70_281，登记 70_400。
    "docs/contracts/ai-proposal.md": 70_400,
    # 2026-12-12（Wave 4）：新增「字体内核与逐字回退」一节（§3.8.2.4）。那 5 条
    #   不变量都是「改之前不知道就会踩」的（FreeType 不做逐字回退 / 禁止 fontTools /
    #   整行统一基线 / 两遍绘制 / ASS 的 Default 要换安全字体），无法再压进测试名里。
    #   实测 46_583，按「实测值 + 约 100 字节余量」登记。其余条目不动。
    # 2026-12-12（Wave 5）：码控口径整块重写——感知 5 档与旧 key 映射、安全带滑杆
    #   （RF 25→15.5 / VT q 58→86）、ABR 的 bpp 防呆、编码引擎三态与「性能档不再换画质」、
    #   VT 的 spatial_aq/cabac/main10、零拷贝为什么不能带 -color_*。这些全是「改之前
    #   不知道就会踩」的不变量（旧曲线/旧 -prio_speed 都出过用户可见事故），
    #   实测 49_006，按「实测值 + 约 50 字节余量」登记。其余条目不动。
    # 2026-12-13（导出体验对标 HandBrake，E1–E9）：新增 §3.8.2.5 一段不变量——
    #   进度数学只有一份 / 任务条恒 64px 两行 / Dock 无窗口 no-op 且终态复位 /
    #   暂停必须先 SIGCONT 再 terminate / 预设一步历史 / 文件名预览与落盘同一实现 /
    #   真实管线必须回显 / 改帧率必关零拷贝 / MKV 才封 ASS。这九条每一条都对应一次
    #   用户可见事故的形态，无法压进测试名里；实测 51_131，按「实测值 + 约 70 字节
    #   余量」登记。上一轮 49_060 的余量本来只剩 ~50 字节，压不进去。
    # 2026-12-14（P1/P2/P6/P7）：新增四条「改之前不知道就会踩」的不变量——
    #   ① 图层高度必须除以 `sprite_scale`（漏除＝2:1 压扁字幕，实测墨迹比 6.18→12.73）；
    #   ② 进度必须补发 100%（整型 pct 封顶 99 → 界面永远 98.11%）；
    #   ③ Dock 底图三级兜底（打包版 build/ 不进 bundle）与按 holdingSource 收尾；
    #   ④ 批量绑封面端点 `POST /api/media/cover` 的 include_siblings 边界。
    #   四条都已压到 1–3 行，再压只能删旧条文；实测 53_312，登记值 + 约 90 字节余量。
    "docs/contracts/export-and-prompt.md": 53_400,
    # 2026-12-12（内存生命周期 P0）：退出序列新增「flush → 卸载本机 LM Studio 模型 →
    #   stopSidecarAndWait → 删临时文件」与「1.5s 无 ACK 兜底 / 双击 ⌘Q 强制退」。
    #   这四条是**改退出代码前不知道就会踩**的不变量（顺序颠倒＝刷盘请求打向已死端口；
    #   不等进程树＝孤儿 sidecar 占几 GB），无法压进测试名里。实测 27_195，按实测值
    #   + 约 100 字节余量登记。
    # 2026-12-12（问题四 C5）：新增「退出前清理：三层存储治理」——默认策略表（当前影片
    #   代理保留 / 无快照碎片保留 / 未知一律保留）、`quitCleanup` 四档策略与 `auto-default`
    #   为什么必需、`quit:prompt` 与 `quit:get` 必须同口径、`window:set-media` 这条新通道、
    #   以及「裸调 audio_cache.prune(0) 会打到真实 CACHE_DIR」这条会**删掉用户数据**的红线。
    #   全部是「改之前不知道就会踩」的不变量，压不进测试名。实测 30_518，按实测值 + 约
    #   100 字节余量登记（原 27_300 是按旧的两类清单定的）。
    # 2026-12-16：新增 §3.10 工作区持久化、存储治理与受管媒体库契约。
    "docs/contracts/desktop-lifecycle.md": 32_600,
    "docs/contracts/params-and-presets.md": 19_000,
    # 2026-12-12（内存生命周期 P0/P1/P2）：新增「内存生命周期专项」——六条必须一直成立的
    #   释放/`$effect` 纪律（清理不许 import torch / 共享缓存收口 / 冷启动不预热 /
    #   长片峰值与时长解耦 / 历史任务结果裁剪 / `$effect` 不许读写同一批状态）。
    #   这是**跨会话接手时的第一道护栏**，与 AGENTS.md 的「验证时机」同性质，压缩会直接
    #   丢约束（P2 的两个死循环根因就藏在这类「看起来只是状态同步」的写法里）。
    #   实测 10_890，按实测值 + 约 100 字节余量登记。
    "docs/contracts/in-progress.md": 11_000,
    "docs/contracts/verification-tiers.md": 10_000,
    "docs/contracts/engineering-practice.md": 7_000,
}


def test_contract_docs_stay_within_budget():
    """契约文档体积只许变短：胖了就是「每次改这块都要先读几万字」。"""
    offenders: list[str] = []
    has_docs = DOCS.exists()
    for rel, budget in DOC_SIZE_BUDGET.items():
        if rel.startswith("docs/") and not has_docs:
            continue
        path = REPO_ROOT / rel
        assert path.exists(), f"预算表里的文档不见了：{rel}（改路径时同步更新 DOC_SIZE_BUDGET）"
        size = len(path.read_text(encoding="utf-8").encode("utf-8"))
        if size > budget:
            offenders.append(f"{rel}: {size} 字节（预算 {budget}，超出 {size - budget}）")

    assert offenders == [], (
        "这些文档超出体积预算（阶段 e 压下来的结果被涨回去了）：\n"
        + "\n".join(offenders)
        + "\n\n先问一句「这段能不能变成测试或删掉」，确实要留就调大预算并在提交信息里写理由。"
    )


# ---------------------------------------------------------------- 契约里的数字 vs 代码（2026-12-11 / P1-4）
#
# 为什么补这一条：本文件上面三条只管「链接能不能解析、路径在不在、体积超没超」，
# **不读任何数字**。于是 `review-console.md` 里那句「≤50 步」谁也没在看——它只是
# 一段注释。`desktop/test/reviewConstants.test.mjs` 锁死了代码侧（`server/sessions.py`
# 的 `HISTORY_LIMIT` 必须是 50），但它的注释把文档侧推给了「tests/test_docs_health.py
# 负责」，而那边当时并没有这条断言，等于两头都以为对方在看。
#
# 做法：从**代码**读出真值，再去**契约**里断言同一个数字出现过。方向很重要——
# 反过来（从文档读数字去断言代码）会让改代码变成改文档的副产品；这里只要求
# 「文档别写着过期的数」。
#
# 目前只收一条，够用即可。再加数字时的判据：它必须（a）在代码里是单一常量、
# （b）写错会直接误导实现（不是「大概是这个量级」的叙述性数字）。


def test_contract_history_limit_matches_code():
    """契约里的「50 步」必须等于 `server/sessions.py` 的 `HISTORY_LIMIT`。"""
    if not DOCS.exists():
        pytest.skip("docs/ 仅本地保留，不随仓库分发")
    sessions = (REPO_ROOT / "server" / "sessions.py").read_text(encoding="utf-8")
    match = re.search(r"^HISTORY_LIMIT\s*=\s*(\d+)", sessions, re.MULTILINE)
    assert match, "server/sessions.py 里找不到 HISTORY_LIMIT（改常量名时同步更新本用例）"
    limit = match.group(1)

    console = (DOCS / "contracts" / "review-console.md").read_text(encoding="utf-8")
    editing = (DOCS / "contracts" / "review" / "editing-history.md").read_text(encoding="utf-8")
    # 两处会误导实现的表述：红线表里的「≤N 步」与正文里的「**N 步统一工作区历史**」
    assert f"≤{limit} 步" in console, (
        f"review-console.md 的红线表没有写「≤{limit} 步」（代码 HISTORY_LIMIT={limit}）。\n"
        "改常量就得同步契约，否则下一个人照文档实现会写错上限。"
    )
    assert f"**{limit} 步统一工作区历史**" in editing, (
        f"review/editing-history.md §3.4.2 的标题不是「**{limit} 步统一工作区历史**」"
        f"（代码 HISTORY_LIMIT={limit}）"
    )
