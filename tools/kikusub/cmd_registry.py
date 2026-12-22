"""`kikusub` CLI 静态命令模块注册中心。

集中承载全部 `cmd_*.py` 的静态导入与子动作属性名，兼顾 PyInstaller 静态分析
（`build/pack/kikusub.spec`）与 `kikusub.py` 的 146 行预算。严禁使用 `importlib` 动态导入。
"""

from __future__ import annotations

try:
    from tools.kikusub import cmd_ai as _cmd_ai_mod
    from tools.kikusub import cmd_ai_cloud as _cmd_ai_cloud_mod
    from tools.kikusub import cmd_backup as _cmd_backup_mod
    from tools.kikusub import cmd_batch as _cmd_batch_mod
    from tools.kikusub import cmd_collection as _cmd_collection_mod
    from tools.kikusub import cmd_cues as _cmd_cues_mod
    from tools.kikusub import cmd_diag as _cmd_diag_mod
    from tools.kikusub import cmd_export as _cmd_export_mod
    from tools.kikusub import cmd_lexicon as _cmd_lexicon_mod
    from tools.kikusub import cmd_prompts as _cmd_prompts_mod
    from tools.kikusub import cmd_rescue as _cmd_rescue_mod
    from tools.kikusub import cmd_script as _cmd_script_mod
    from tools.kikusub import cmd_style as _cmd_style_mod
    from tools.kikusub import cmd_system as _cmd_system_mod
    from tools.kikusub import cmd_ui as _cmd_ui_mod
    from tools.kikusub import cmd_uncertain as _cmd_uncertain_mod
except ImportError:  # pragma: no cover - 直接运行脚本或 PyInstaller 冻结态回退同级导入
    import cmd_ai as _cmd_ai_mod  # type: ignore[no-redef]
    import cmd_ai_cloud as _cmd_ai_cloud_mod  # type: ignore[no-redef]
    import cmd_backup as _cmd_backup_mod  # type: ignore[no-redef]
    import cmd_batch as _cmd_batch_mod  # type: ignore[no-redef]
    import cmd_collection as _cmd_collection_mod  # type: ignore[no-redef]
    import cmd_cues as _cmd_cues_mod  # type: ignore[no-redef]
    import cmd_diag as _cmd_diag_mod  # type: ignore[no-redef]
    import cmd_export as _cmd_export_mod  # type: ignore[no-redef]
    import cmd_lexicon as _cmd_lexicon_mod  # type: ignore[no-redef]
    import cmd_prompts as _cmd_prompts_mod  # type: ignore[no-redef]
    import cmd_rescue as _cmd_rescue_mod  # type: ignore[no-redef]
    import cmd_script as _cmd_script_mod  # type: ignore[no-redef]
    import cmd_style as _cmd_style_mod  # type: ignore[no-redef]
    import cmd_system as _cmd_system_mod  # type: ignore[no-redef]
    import cmd_ui as _cmd_ui_mod  # type: ignore[no-redef]
    import cmd_uncertain as _cmd_uncertain_mod  # type: ignore[no-redef]


CMD_MODULES = (
    _cmd_cues_mod,
    _cmd_uncertain_mod,
    _cmd_ai_mod,
    _cmd_export_mod,
    _cmd_diag_mod,
    _cmd_ui_mod,
    _cmd_batch_mod,
    _cmd_system_mod,
    _cmd_style_mod,
    _cmd_prompts_mod,
    _cmd_script_mod,
    _cmd_ai_cloud_mod,
    _cmd_lexicon_mod,
    _cmd_backup_mod,
    _cmd_collection_mod,
)

SUB_ATTRS = (
    "job_action",
    "scope_action",
    "local_llm_action",
    "handoff_action",
    "relay_action",
    "chapters_action",
    "glossary_action",
    "lexicon_action",
    "fillers_action",
    "export_action",
    "ui_action",
    "batch_action",
    "system_action",
    "style_action",
    "prompts_action",
    "script_action",
    "translate_action",
    "alt_action",
    "bookmark_action",
    "uncertain_action",
    "draft_action",
    "ai_action",
    "anki_action",
    "backup_action",
    "collection_action",
)

__all__ = ["CMD_MODULES", "SUB_ATTRS", "_cmd_rescue_mod"]
