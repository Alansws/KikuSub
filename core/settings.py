"""应用级设置（JSON 落盘，原子写）。

只放「跨会话需要记住、且后端要知道」的偏好；纯界面状态（主题、波形高度、TTS 默认偏好）
留在渲染进程的 localStorage。这样服务层不用关心 UI 细节。

当前字段：

- `enabled_engines`：工具栏与转写页允许使用的引擎；引擎配置页的开关写这里。
- `export_dir`：字幕默认导出目录。空字符串表示沿用 `OUTPUT_DIR`
  （打包后是 `~/Library/Application Support/KikuSub/outputs`），保证老用户升级后
  还能在原来的地方找到已经转写的字幕。
- `video_export_dir`：成片导出目录。空字符串表示跟随 `export_dir`；成片通常很大，
  所以允许单独放到另一块磁盘。
- `chapter_name_template`：章节自动命名模板。`{num}` = 中文数字（一、二、…），
  `{n}` = 阿拉伯数字；默认 `章节{num}`。模板里没有占位符时自动补 ` {num}`，否则
  每个新章节都会叫同一个名字。
- `chapter_auto_renumber`：插删章节时是否自动按时间顺序重排模板编号（默认 `True`；
  仅重排命中模板的自动名章节，用户自定义名称永不动）。
- `lexicon_inject`：个人词库要不要注入**锁轴润色**的提示词。只有两档
  （`off` / `polish`，默认 `off`）：翻译最怕串题材，而润色只需要「错写 → 正确写法」
  这一条信息，污染面小得多。将来要开 `all` 必须同时改 `core/ai_translate.py`
  并补单测——那是一个独立的改动，不要顺手加（执行方案 §2.6 D-3）。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from . import engines
from .paths import OUTPUT_DIR, SETTINGS_PATH
from .textio import write_text_atomic

log = logging.getLogger(__name__)

DEFAULT_AI_BASE_URL = "https://api.deepseek.com"
# 分块条数的允许区间：太小会让模型丢掉上下文，太大会撞输出上限。
DEFAULT_CHAPTER_TEMPLATE = "章节{num}"
# 章节命名模板最长多少字：够放「第{num}章 · 场景」这种，又不至于撑爆时间轴标签。
MAX_CHAPTER_TEMPLATE = 40
CHUNK_RANGE = (20, 2000)
CONTEXT_RANGE = (0, 30)
# 本地 LM Studio 的上下文档位；默认 2048，省内存且对单句判定足够。
LOCAL_CONTEXT_CHOICES = (2048, 4096, 8192)
DEFAULT_LOCAL_CONTEXT = 2048
#: 本机 LM Studio 托管模型的空闲卸载阈值（秒）；下限由 `core.local_model_idle` 收。
DEFAULT_LOCAL_LLM_IDLE_SECONDS = 300
#: `local_llm_idle_seconds` 的合法区间：0 = 关闭空闲自动卸载，上限一天。
LOCAL_LLM_IDLE_RANGE = (0, 86400)

#: 个人词库注入档位：只允许两档，`polish` = 只在锁轴润色 / 重排润色时注入。
LEXICON_INJECT_CHOICES = ("off", "polish")
DEFAULT_LEXICON_INJECT = "off"

MEDIA_IMPORT_MODES = ("leave", "copy", "ask")

DEFAULTS: dict = {
    "enabled_engines": list(engines.DEFAULT_ENABLED),
    "export_dir": "",
    "video_export_dir": "",
    "chapter_name_template": "章节{num}",
    # 插删章节时自动按时间顺序重排模板编号（只动模板自动名，绝不改用户自定义名）。
    "chapter_auto_renumber": True,
    # ---- AI（实验功能）----
    # 密钥**不在这里**：它由桌面端 `desktop/main/aikey.cjs` 用本机主密钥做 AES-256-GCM
    # 加密后存在 `preferences.json` 的 `aik1:` 密文里（主密钥 `{dataDir}/.ai-key`，0600），
    # 渲染进程每次请求经 `X-AI-Key` 头带一次；服务层既不读取也不落盘、不写日志
    # （三方案对比见归档件 `docs/archive/AI优化与翻译-开发文档-2026-11.md` §11.4：不用 safeStorage）。
    "ai_enabled": False,
    "ai_base_url": DEFAULT_AI_BASE_URL,
    "ai_model": "deepseek-flash",
    "ai_max_chunk_cues": 200,
    "ai_translate_chunk_cues": 120,
    "ai_context_cues": 5,
    # 单句 AI 判定的可选模型覆盖；两个都空 = 跟随上面的全局 AI 配置。
    # Key 也不在这里：覆盖 Key 与全局 Key 一样由主进程 `aiKey`（scope=arbitrate）加密保存。
    "ai_arbitrate_base_url": "",
    "ai_arbitrate_model": "",
    # 本地 LM Studio 重载档位；只有点「加载 / 重载本地模型」时使用。
    "ai_local_context": DEFAULT_LOCAL_CONTEXT,
    # ---- 本地大模型的内存生命周期（2026-12-12）----
    # 退出时是否卸载 KikuSub 托管加载的本机 LM Studio 模型。默认 **开**：
    # 27B 模型在 LM Studio 里是 `mmap+mlock` 锁定的联动内存（本机实测 16.16 GB），
    # 不卸载的话彻底退出 KikuSub 也拿不回来。
    "auto_unload_local_llm_on_quit": True,
    # 托管模型空闲多少秒后自动卸载（0 或负数视为「不自动卸」）。默认 300s：
    # 连续单句复核 / 看图不会反复冷加载，而跑完一部片之后内存能自己回来。
    "local_llm_idle_seconds": DEFAULT_LOCAL_LLM_IDLE_SECONDS,
    # 两版不一致时自动触发一次单句判定；默认关闭，避免无形消耗额度。
    "ai_auto_arbitrate": False,
    # ---- 个人词库 ----
    # 只注入「本批次命中」的那几条，且只有两档。默认关：个人库是提示不是法条，
    # 没人主动开就不该出现在任何提示词里。
    "lexicon_inject": DEFAULT_LEXICON_INJECT,
    # ---- 媒体入库策略（仿 FCP：保留在原位 / 拷贝到资源库 / 每次询问）----
    "media_import_mode": "leave",
    "library_dir": "",
}

def _normalize(raw: dict | None) -> dict:
    data = dict(DEFAULTS)
    if not isinstance(raw, dict):
        return data

    enabled = raw.get("enabled_engines")
    if isinstance(enabled, list):
        picked = {str(item) for item in enabled}
        # 保持注册表顺序，前端/DOM 不会因为勾选顺序跳来跳去
        data["enabled_engines"] = [key for key in engines.KEYS if key in picked]
    export = raw.get("export_dir")
    if isinstance(export, str):
        data["export_dir"] = export.strip()
    video_export = raw.get("video_export_dir")
    if isinstance(video_export, str):
        data["video_export_dir"] = video_export.strip()
    template = raw.get("chapter_name_template")
    if isinstance(template, str):
        data["chapter_name_template"] = normalize_chapter_template(template)
    auto_renumber = raw.get("chapter_auto_renumber")
    if isinstance(auto_renumber, bool):
        data["chapter_auto_renumber"] = auto_renumber

    if isinstance(raw.get("ai_enabled"), bool):
        data["ai_enabled"] = raw["ai_enabled"]
    base_url = raw.get("ai_base_url")
    if isinstance(base_url, str) and base_url.strip():
        data["ai_base_url"] = base_url.strip().rstrip("/")
    model = raw.get("ai_model")
    if isinstance(model, str) and model.strip():
        data["ai_model"] = model.strip()
    arbitrate_url = raw.get("ai_arbitrate_base_url")
    if isinstance(arbitrate_url, str):
        data["ai_arbitrate_base_url"] = arbitrate_url.strip().rstrip("/")
    arbitrate_model = raw.get("ai_arbitrate_model")
    if isinstance(arbitrate_model, str):
        data["ai_arbitrate_model"] = arbitrate_model.strip()
    local_context = raw.get("ai_local_context")
    if isinstance(local_context, int) and not isinstance(local_context, bool):
        if local_context in LOCAL_CONTEXT_CHOICES:
            data["ai_local_context"] = local_context
    auto_arbitrate = raw.get("ai_auto_arbitrate")
    if isinstance(auto_arbitrate, bool):
        data["ai_auto_arbitrate"] = auto_arbitrate
    unload_on_quit = raw.get("auto_unload_local_llm_on_quit")
    if isinstance(unload_on_quit, bool):
        data["auto_unload_local_llm_on_quit"] = unload_on_quit
    idle_seconds = raw.get("local_llm_idle_seconds")
    if isinstance(idle_seconds, int) and not isinstance(idle_seconds, bool):
        low, high = LOCAL_LLM_IDLE_RANGE
        data["local_llm_idle_seconds"] = max(low, min(high, idle_seconds))
    inject = raw.get("lexicon_inject")
    if isinstance(inject, str) and inject.strip().lower() in LEXICON_INJECT_CHOICES:
        data["lexicon_inject"] = inject.strip().lower()
    for key, low, high in (
        ("ai_max_chunk_cues", *CHUNK_RANGE),
        ("ai_translate_chunk_cues", *CHUNK_RANGE),
        ("ai_context_cues", *CONTEXT_RANGE),
    ):
        value = raw.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            data[key] = max(low, min(high, value))
    import_mode = raw.get("media_import_mode")
    if isinstance(import_mode, str) and import_mode.strip() in MEDIA_IMPORT_MODES:
        data["media_import_mode"] = import_mode.strip()
    lib_dir = raw.get("library_dir")
    if isinstance(lib_dir, str):
        data["library_dir"] = lib_dir.strip()
    return data


def normalize_chapter_template(raw: str | None) -> str:
    """把用户输入的模板收敛成一定带占位符、长度受控的样子。

    - 空值 / 全空白 → 默认 `章节{num}`；
    - 没有 `{num}` 也没有 `{n}` → 末尾补 ` {num}`（否则每个章节同名，等于没命名）；
    - 超长时截的是**前缀**，占位符留在末尾——截掉占位符等于把命名变成固定文案。
    """
    text = (raw or "").strip()
    if not text:
        return DEFAULT_CHAPTER_TEMPLATE
    if "{num}" in text:
        placeholder = "{num}"
    elif "{n}" in text:
        placeholder = "{n}"
    else:
        placeholder = "{num}"
        text = f"{text} {placeholder}"
    if len(text) <= MAX_CHAPTER_TEMPLATE:
        return text
    room = max(1, MAX_CHAPTER_TEMPLATE - len(placeholder) - 1)
    prefix = text.replace(placeholder, "").strip()[:room].strip()
    if not prefix:
        return DEFAULT_CHAPTER_TEMPLATE
    return f"{prefix} {placeholder}"


def resolve_export_dir(data: dict | None = None, fallback: Path | None = None) -> Path:
    """把设置里的导出目录解析成绝对路径。

    - 空值 / 相对路径 / 无法解析的值一律回退到 `fallback`（默认 `OUTPUT_DIR`），
      避免用户手改 settings.json 之后把字幕写到不可预期的位置；
    - 目录是否存在不在这里判断：转写落盘前 `mkdir(parents=True)`，导出接口也会
      自己创建目录。
    """
    raw = str((data or {}).get("export_dir") or "").strip()
    if raw:
        try:
            candidate = Path(raw).expanduser()
            if candidate.is_absolute():
                return candidate.resolve()
        except OSError as exc:
            # 用户设的目录解析不了时回退默认目录，但必须留痕：
            # 否则字幕会悄悄写到别处，用户以为设置没生效。
            log.warning("导出目录不可用，回退默认 | raw=%s | %s", raw, exc)
    return Path(fallback or OUTPUT_DIR).expanduser().resolve()


def resolve_video_export_dir(data: dict | None = None, fallback: Path | None = None) -> Path:
    """成片目录：优先 `video_export_dir`，空值回退到 `export_dir`，再回退到输出目录。"""
    current = data or {}
    raw = str(current.get("video_export_dir") or "").strip()
    if raw:
        try:
            candidate = Path(raw).expanduser()
            if candidate.is_absolute():
                return candidate.resolve()
        except OSError as exc:
            log.warning("成片目录不可用，回退默认 | raw=%s | %s", raw, exc)
    return resolve_export_dir(current, fallback)


def load_settings(path: Path | None = None) -> dict:
    target = Path(path or SETTINGS_PATH)
    if not target.exists():
        return dict(DEFAULTS)
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log.warning("设置文件读取失败，使用默认值 | %s", target, exc_info=True)
        return dict(DEFAULTS)
    return _normalize(raw)


def save_settings(patch: dict, path: Path | None = None) -> dict:
    """合并式更新：只覆盖 patch 里出现的字段。"""
    target = Path(path or SETTINGS_PATH)
    current = load_settings(target)
    merged = dict(current)
    if "enabled_engines" in patch:
        merged["enabled_engines"] = patch.get("enabled_engines")
    if "export_dir" in patch:
        merged["export_dir"] = patch.get("export_dir") or ""
    if "video_export_dir" in patch:
        merged["video_export_dir"] = patch.get("video_export_dir") or ""
    if "chapter_name_template" in patch:
        merged["chapter_name_template"] = patch.get("chapter_name_template") or ""
    if "chapter_auto_renumber" in patch:
        merged["chapter_auto_renumber"] = patch.get("chapter_auto_renumber")
    for key in (
        "ai_enabled",
        "ai_base_url",
        "ai_model",
        "ai_max_chunk_cues",
        "ai_translate_chunk_cues",
        "ai_context_cues",
        "ai_arbitrate_base_url",
        "ai_arbitrate_model",
        "ai_local_context",
        "ai_auto_arbitrate",
        "auto_unload_local_llm_on_quit",
        "local_llm_idle_seconds",
        "lexicon_inject",
        "media_import_mode",
        "library_dir",
    ):
        if key in patch:
            merged[key] = patch[key]
    normalized = _normalize(merged)
    try:
        write_text_atomic(target, json.dumps(normalized, ensure_ascii=False, indent=2) + "\n")
    except OSError:
        log.exception("设置文件写入失败 | %s", target)
        raise
    log.info(
        "设置已更新 | enabled_engines=%s | export_dir=%s | video_export_dir=%s | path=%s",
        ",".join(normalized["enabled_engines"]) or "(无)",
        normalized["export_dir"] or "(默认输出目录)",
        normalized["video_export_dir"] or "(跟随字幕导出目录)",
        target,
    )
    return normalized
