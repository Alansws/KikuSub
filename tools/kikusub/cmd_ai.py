"""`kikusub` AI 提案/外带中转/交接/本机模型/结构/词库命令族（T6 从 kikusub.py 拆出）。"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path

try:
    from tools.kikusub.cli_common import (
        JOB_TIMEOUT,
        CliError,
    Client,
    _db,
    _decode_srt,
    _json_out,
    _parse_handoff_time,
    _parse_indices_spec,
    _tc,
    auto_checkpoint,
    table,
    try_session_audio_channels,
    )
except ImportError:  # pragma: no cover - 直接运行脚本或 PyInstaller 冻结态回退同级导入
    from cli_common import (  # type: ignore[no-redef]
        JOB_TIMEOUT,
        CliError,
    Client,
    _db,
    _decode_srt,
    _json_out,
    _parse_handoff_time,
    _parse_indices_spec,
    _tc,
    auto_checkpoint,
    table,
    try_session_audio_channels,
    )


def _check_prompt_freshness(
    client: Client,
    kind: str,
    min_i: int | None,
    max_i: int | None,
) -> str:
    """检查最近一次 `prompts render` 是否覆盖当前提交批次（软提醒，读取失败静默跳过）。"""
    try:
        state_path = (
            Path(tempfile.gettempdir())
            / f"kikusub_prompt_state_{client.port}_{client.project_id or 'default'}.json"
        )
        if not state_path.exists():
            return f"尚未检测到 {kind} 模板渲染记录，建议先执行 `kikusub prompts render --kind {kind}`。"
        raw = json.loads(state_path.read_text(encoding="utf-8"))
        slot = raw.get(kind) if isinstance(raw, dict) else None
        if not isinstance(slot, dict):
            return f"尚未检测到 {kind} 模板渲染记录，建议先执行 `kikusub prompts render --kind {kind}`。"
        ts = float(slot.get("ts") or 0.0)
        if ts > 0 and (time.time() - ts) > 1800.0:
            return f"上次渲染 {kind} 模板已超过 30 分钟，建议重新执行 `kikusub prompts render --kind {kind}`。"
        rendered_total = int(slot.get("total") or 0)
        if rendered_total > 0:
            try:
                cues_res = client.get("/api/cues")
                cur_total = len(cues_res.get("cues") or []) if isinstance(cues_res, dict) else 0
                if cur_total > 0 and cur_total != rendered_total:
                    return f"字幕总条数已变化（渲染时 {rendered_total} 条 → 当前 {cur_total} 条），建议重新渲染模板。"
            except CliError:
                pass
        r_from = int(slot.get("from") or 1)
        r_to = int(slot.get("to") or 0)
        if min_i is not None and max_i is not None and r_to > 0:
            if max_i < r_from or min_i > r_to:
                return f"当前提交区间 {min_i}-{max_i} 与上次渲染区间 {r_from}-{r_to} 无交集，建议先渲染当前批次模板。"
    except Exception:  # noqa: BLE001
        return ""
    return ""


def _compute_source_digest(texts: list[str]) -> str:
    """与 references/digest.md 逐字节一致的 sha256 源指纹。"""
    lines = [f"{idx}\t{str(text or '').strip()}" for idx, text in enumerate(texts, start=1)]
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def _hydrate_auto_digest_proposal(
    client: Client,
    kind: str,
    data: dict,
    *,
    start: int | None = None,
    end: int | None = None,
    lang: str = "",
) -> dict:
    """将轻量补丁 JSON 补全为标准提案结构（自动拉取实时原文并计算 source.digest）。

    支持两种轻量形态：
    1. `{"items": [{"i": 4, "after": "...", "note": "..."}, ...]}`
    2. `{"4": "...", "9": "..."}`（顶层键全为 1-based 整数字符串）
    若调用方显式携带了非空 `before`，会逐条校验与实时原文一致，不匹配即拒绝防漂移。
    """
    if client.is_sensitive():
        raise CliError("Sensitive 模式下不支持 --auto-digest，请按敏感模式流程提交标准提案。")

    patch_map: dict[int, dict] = {}
    if isinstance(data.get("items"), list):
        for raw in data["items"]:
            if not isinstance(raw, dict):
                raise CliError("轻量提案 items[] 中每项必须是对象")
            raw_i = raw.get("i")
            if isinstance(raw_i, bool) or not isinstance(raw_i, int) or raw_i < 1:
                raise CliError(f"轻量提案条号 i 必须为 >= 1 的整数：{raw_i!r}")
            if raw_i in patch_map:
                raise CliError(f"轻量提案包含重复条号 i={raw_i}")
            if "after" not in raw:
                raise CliError(f"轻量提案条号 i={raw_i} 缺少 after 字段")
            patch_map[raw_i] = {
                "after": str(raw.get("after") if raw.get("after") is not None else ""),
                "before": str(raw["before"]) if raw.get("before") is not None else None,
                "note": str(raw.get("note") or ""),
            }
    elif data and all(isinstance(k, str) and k.isdigit() and int(k) >= 1 for k in data.keys()):
        for k, v in data.items():
            idx_i = int(k)
            if isinstance(v, dict):
                if "after" not in v:
                    raise CliError(f"轻量提案条号 i={idx_i} 缺少 after 字段")
                patch_map[idx_i] = {
                    "after": str(v.get("after") if v.get("after") is not None else ""),
                    "before": str(v["before"]) if v.get("before") is not None else None,
                    "note": str(v.get("note") or ""),
                }
            else:
                patch_map[idx_i] = {
                    "after": str(v if v is not None else ""),
                    "before": None,
                    "note": "",
                }
    else:
        raise CliError(
            '--auto-digest 需要 {"items": [{"i": N, "after": "..."}]} 或 {"N": "..."} 格式的轻量 JSON'
        )

    src_range = (data.get("source") or {}).get("range") if isinstance(data.get("source"), dict) else None
    lo = start
    hi = end
    if lo is None and isinstance(src_range, dict) and isinstance(src_range.get("from"), int):
        lo = int(src_range["from"])
    if hi is None and isinstance(src_range, dict) and isinstance(src_range.get("to"), int):
        hi = int(src_range["to"])
    if patch_map:
        if lo is None:
            lo = min(patch_map)
        if hi is None:
            hi = max(patch_map)
    if lo is None or hi is None or lo < 1 or hi < lo:
        raise CliError("无法确定 --auto-digest 区间，请提供有效 items 或显式传 --from / --to")

    out_of_range = sorted(i for i in patch_map if i < lo or i > hi)
    if out_of_range:
        raise CliError(f"轻量提案包含超出区间 {lo}–{hi} 的条号：{out_of_range[:5]}")

    cues_res = client.get("/api/cues")
    live_cues = list(cues_res.get("cues") or cues_res.get("items") or []) if isinstance(cues_res, dict) else []
    total = len(live_cues)
    if total == 0:
        raise CliError("当前工程暂无字幕，无法使用 --auto-digest")
    if hi > total:
        raise CliError(f"--auto-digest 区间终点 {hi} 超出当前总条数 {total}，请先刷新条号")

    slice_cues = live_cues[lo - 1 : hi]
    before_texts = [str(c.get("text") or "") for c in slice_cues]

    if kind == "translate":
        missing_idx = [i for i in range(lo, hi + 1) if i not in patch_map]
        if missing_idx:
            raise CliError(
                f"translate --auto-digest 区间 {lo}–{hi} 缺少 {len(missing_idx)} 条译文（如 {missing_idx[:5]}），"
                "请补齐或改用 kikusub translate-gap"
            )

    built_items: list[dict] = []
    for offset, live_text in enumerate(before_texts):
        cue_i = lo + offset
        entry = patch_map.get(cue_i)
        if entry is not None:
            if entry["before"] is not None and entry["before"].strip() != live_text.strip():
                raise CliError(
                    f"第 {cue_i} 条原文已漂移（期望 {entry['before']!r}，当前为 {live_text!r}），请先刷新字幕后再提交",
                    error_code="SOURCE_DRIFT",
                )
            item: dict = {"i": cue_i, "before": live_text, "after": entry["after"]}
            if entry["note"]:
                item["note"] = entry["note"]
        else:
            item = {"i": cue_i, "before": live_text, "after": live_text}
        built_items.append(item)

    hydrated: dict = {
        "version": 1,
        "kind": kind,
        "src_lang": str(data.get("src_lang") or "ja"),
        "source": {
            "count": len(before_texts),
            "digest": _compute_source_digest(before_texts),
            "range": {"from": lo, "to": hi},
        },
        "items": built_items,
    }
    if kind == "translate":
        hydrated["dst_lang"] = lang or str(data.get("dst_lang") or "")
    return hydrated


def cmd_propose(client: Client, args) -> dict:
    path = Path(args.file).expanduser()
    if not path.exists():
        raise CliError(f"提案文件不存在：{path}")
    apply_now = bool(getattr(args, "apply", False))

    if args.kind == "structure":
        text = _decode_srt(path, "")
        payload = client.post("/api/ai/structure/from-json", {"text": text})
        ops = list(payload.get("ops") or [])
        summary: dict = {
            "kind": "structure",
            "path": payload.get("path"),
            "ops": len(ops),
            "summary": payload.get("summary"),
            "warnings": payload.get("warnings") or [],
            "applied": False,
        }
        if apply_now and ops:
            auto_checkpoint(client, "应用 structure 建议前")
            accept = [idx for idx, op in enumerate(ops) if op.get("valid", True)]
            if not accept:
                accept = list(range(len(ops)))
            applied = client.post(
                "/api/ai/structure/apply",
                {"accept": accept, "revision": str(payload.get("revision") or "")},
            )
            summary["applied"] = True
            summary["applied_ops"] = applied.get("applied", len(accept))
            summary["changed"] = applied.get("changed", 0)
            summary["output_count"] = applied.get("output_count", applied.get("count"))
            summary["can_undo"] = bool(applied.get("can_undo"))
    elif args.kind == "reshape":
        text = _decode_srt(path, "")
        body = {"text": text, "from_index": int(args.start), "to_index": args.end}
        payload = client.post("/api/ai/reshape/proposal", body)
        summary = {
            "kind": "reshape",
            "path": payload.get("path"),
            "count": payload.get("count"),
            "range": payload.get("range"),
            "applied": False,
        }
        if apply_now:
            loaded = client.get("/api/ai/reshape/proposal")
            span = loaded.get("range") or payload.get("range") or {}
            source = loaded.get("source") or {}
            auto_checkpoint(client, "应用 reshape 重排前")
            applied = client.post(
                "/api/ai/reshape/apply",
                {
                    "cues": loaded.get("cues") or [],
                    "from_index": int(span.get("from") or args.start),
                    "to_index": span.get("to") if span.get("to") is not None else args.end,
                    "digest": str(source.get("digest") or ""),
                },
            )
            rep = applied.get("replace") or {}
            summary["applied"] = True
            summary["replaced"] = rep.get("replaced")
            summary["inserted"] = rep.get("inserted")
            summary["output_count"] = applied.get("count")
            summary["can_undo"] = bool(applied.get("can_undo"))
    else:
        try:
            data = json.loads(path.read_text("utf-8"))
        except ValueError as exc:
            raise CliError(f"不是合法的提案 JSON：{path}（{exc}）") from exc
        if not isinstance(data, dict):
            raise CliError("提案 JSON 顶层必须是对象（见 docs/contracts/ai-proposal.md）")
        if getattr(args, "auto_digest", False):
            data = _hydrate_auto_digest_proposal(
                client,
                args.kind,
                data,
                start=getattr(args, "start", None),
                end=getattr(args, "end", None),
                lang=str(getattr(args, "lang", "") or ""),
            )
        if args.kind == "translate":
            raw_items = data.get("items") if isinstance(data.get("items"), list) else []
            item_indices = [
                int(it["i"])
                for it in raw_items
                if isinstance(it, dict) and isinstance(it.get("i"), int) and int(it["i"]) >= 1
            ]
            min_i = min(item_indices) if item_indices else None
            max_i = max(item_indices) if item_indices else None
            sensitive = client.is_sensitive()
            glossary_is_empty = False

            # 硬门禁 1：词表缺译名拦截（404 优雅跳过）
            if not getattr(args, "allow_missing_glossary", False):
                try:
                    gl_res = client.get("/api/glossary")
                    if isinstance(gl_res, dict):
                        glossary_is_empty = bool(
                            int(gl_res.get("count") or 0) == 0
                            and not (gl_res.get("entities") or [])
                            and not (gl_res.get("entries") or [])
                        )
                        missing_cnt = int(gl_res.get("missing_target_count") or 0)
                        if missing_cnt > 0:
                            err_obj: dict = {
                                "gate": "glossary_missing_target",
                                "missing_target_count": missing_cnt,
                                "hint": "请先补齐术语表空 target（或显式传 --allow-missing-glossary 跳过）",
                            }
                            if not sensitive:
                                err_obj["missing_target_canonicals"] = (
                                    gl_res.get("missing_target_canonicals")
                                    or gl_res.get("missing_targets")
                                    or []
                                )
                            raise CliError(
                                json.dumps(err_obj, ensure_ascii=False),
                                error_code="GLOSSARY_MISSING_TARGET",
                            )
                except CliError as exc:
                    if exc.error_code == "GLOSSARY_MISSING_TARGET":
                        raise
                    if exc.status != 404:
                        pass

            # 硬门禁 2：当前提交条号区间内仅拦截高置信乱码 error（声学空档 missed 已降级为 advisory）
            garble_all_indices: set[int] = set()
            garble_errors: list[dict] = []
            qs_range = f"?from_index={min_i}&to_index={max_i}" if (min_i is not None and max_i is not None) else ""
            try:
                g_res = client.get(f"/api/qa/garble{qs_range}")
                if isinstance(g_res, dict):
                    garble_errors = list(g_res.get("errors") or [])
                    for entry in garble_errors + list(g_res.get("warnings") or []):
                        if isinstance(entry, dict) and entry.get("cue_index") is not None:
                            garble_all_indices.add(int(entry["cue_index"]))
            except CliError as exc:
                if exc.status not in (404, 405):
                    pass
            if garble_errors and not getattr(args, "allow_unreviewed", False):
                err_obj = {
                    "gate": "pre_translate_qa",
                    "garble_error_count": len(garble_errors),
                    "garble_error_indices": [
                        int(e["cue_index"]) for e in garble_errors if e.get("cue_index") is not None
                    ],
                    "hint": "请先通过 polish 修正 / rescue 急救 / handoff 登记 / qa garble --dismiss 清零，或显式传 --allow-unreviewed",
                }
                raise CliError(
                    json.dumps(err_obj, ensure_ascii=False),
                    error_code="PRE_TRANSLATE_QA_BLOCKED",
                )

        body = {"kind": args.kind, "proposal": data}
        if args.kind == "translate":
            body["lang"] = args.lang
        if apply_now:
            body["silent_activity"] = True
        payload = client.post("/api/ai/proposal", body)
        summary = {
            "kind": args.kind,
            "path": payload.get("path"),
            "count": payload.get("count"),
            "range": payload.get("range"),
            "warnings": payload.get("warnings") or [],
            "applied": False,
        }
        if args.kind == "translate":
            summary["lang"] = args.lang
            raw_items = data.get("items") if isinstance(data.get("items"), list) else []
            lint_items = [
                {
                    "i": it.get("i"),
                    "before": str(it.get("before") or ""),
                    "after": str(it.get("after") or ""),
                }
                for it in raw_items
                if isinstance(it, dict)
            ]
            raw_style_profile = str(getattr(args, "style_profile", "auto") or "auto").strip()
            lint_profile = "off" if raw_style_profile in {"off", "关闭"} else raw_style_profile
            try:
                lint_res = client.post(
                    "/api/style-memory/lint",
                    {"items": lint_items, "profile": lint_profile},
                )
                if isinstance(lint_res, dict):
                    summary["style_warnings"] = lint_res.get("warnings") or []
                    summary["style_warning_count"] = int(lint_res.get("warning_count") or 0)
                    if lint_res.get("profile") is not None:
                        summary["style_profile"] = lint_res.get("profile")
            except CliError:
                pass
            # 译后反脑补软提醒（纯 stdlib 内联，零 core/ 导入）
            if garble_all_indices:
                import re as _re
                _clean_re = _re.compile(r"[\s\u3000、。，．,.!！?？…‥・:：;；「」『』（）()【】〔〕“”‘’\"'`\-—―ー〜～♪♫]+")
                mismatch_warnings: list[dict] = []
                for it in lint_items:
                    raw_i = it.get("i")
                    if raw_i is None or int(raw_i) not in garble_all_indices:
                        continue
                    if len(_clean_re.sub("", str(it.get("after") or ""))) >= 6:
                        entry = {"i": int(raw_i), "kind": "source_garble_fluent_target"}
                        if not sensitive:
                            entry["message"] = "原文疑似乱码但译文流畅，请先核查并回修原文"
                        mismatch_warnings.append(entry)
                if mismatch_warnings:
                    summary["source_mismatch_warnings"] = mismatch_warnings
            # prompts render 批次新鲜度软提醒
            freshness_warn = _check_prompt_freshness(client, "translate", min_i, max_i)
            if freshness_warn:
                summary["prompt_freshness_warning"] = freshness_warn
            if glossary_is_empty:
                try:
                    disc = client.post("/api/glossary/discover", {"limit": 10, "repeat": 2})
                    anchors = list(disc.get("anchors") or []) if isinstance(disc, dict) else []
                    if anchors:
                        glossary_empty_advisory: dict = {
                            "candidate_count": len(anchors),
                            "hint": (
                                f"当前专名词表为空，但冷启动发现 {len(anchors)} 个高频候选专名；"
                                "建议先执行 `kikusub glossary discover --json` 核查并补录后再批量翻译"
                            ),
                        }
                        if not sensitive:
                            samples = [
                                str(a.get("text") or a.get("canonical") or "").strip()
                                for a in anchors[:5]
                                if isinstance(a, dict)
                            ]
                            samples = [s for s in samples if s]
                            if samples:
                                glossary_empty_advisory["sample_canonicals"] = samples
                        summary["glossary_empty_advisory"] = glossary_empty_advisory
                except CliError:
                    pass
        if apply_now:
            if args.kind == "polish":
                auto_checkpoint(client, "应用 polish 提案前")
                applied = client.post("/api/ai/apply", {"kind": "polish", "proposal": data})
                summary["applied"] = True
                summary["changed"] = applied.get("changed", 0)
                summary["output_count"] = applied.get("count")
                summary["can_undo"] = bool(applied.get("can_undo"))
            elif args.kind == "translate":
                auto_checkpoint(client, f"应用 translate/{args.lang} 提案前")
                applied = client.post(
                    "/api/translations",
                    {"lang": args.lang, "proposal": data},
                )
                summary["applied"] = True
                summary["applied_count"] = applied.get("applied", 0)
                summary["changed"] = applied.get("changed", 0)
                summary["kept_empty"] = applied.get("kept_empty", 0)
                summary["pending"] = applied.get("pending", 0)

    if summary["applied"]:
        summary["next"] = "已自动打检查点并直接应用生效，可用 `kikusub undo` 或 ⌘Z 一步撤回。"
    else:
        summary["next"] = "已提交到审阅队列；可传 `--apply` 直接应用，或回 KikuSub 对照后应用。"

    if args.json:
        _json_out(summary)
        return summary
    verb = "已应用" if summary["applied"] else "已提交"
    print(f"{verb}  {summary['kind']} → {summary.get('path')}")
    if summary.get("count") is not None:
        print(f"条目    {summary['count']} 条" + (f"  ·  范围 {summary['range']}" if summary.get("range") else ""))
    if summary.get("ops") is not None:
        print(f"操作    {summary['ops']} 项  ·  {summary.get('summary') or ''}")
    if summary.get("changed") is not None:
        print(f"变更    {summary['changed']} 处")
    for warning in summary.get("warnings") or []:
        print(f"提醒    {warning}")
    if summary.get("glossary_empty_advisory"):
        print(f"提醒    {summary['glossary_empty_advisory']['hint']}")
    if summary.get("style_warning_count"):
        print(f"风格质检 {summary['style_warning_count']} 处告警（见 JSON style_warnings）")
    print(summary["next"])
    return summary


def cmd_translate_gap(client: Client, args) -> dict:
    path = Path(args.file).expanduser()
    if not path.exists():
        raise CliError(f"补译文件不存在：{path}")
    try:
        raw = json.loads(path.read_text("utf-8"))
    except ValueError as exc:
        raise CliError(f"不是合法的补译 JSON：{path}（{exc}）") from exc
    if isinstance(raw, dict):
        items = raw.get("items")
    elif isinstance(raw, list):
        items = raw
    else:
        items = None
    if not isinstance(items, list) or not items:
        raise CliError('补译 JSON 需为非空列表或包含非空 "items" 数组')
    normalized: list[dict] = []
    for entry in items:
        if not isinstance(entry, dict) or "i" not in entry:
            raise CliError("补译条目必须包含整型字段 i（1 基条号）与 after（译文）")
        try:
            idx = int(entry["i"])
        except (TypeError, ValueError) as exc:
            raise CliError(f"补译条号不合法：{entry.get('i')!r}") from exc
        if idx < 1:
            raise CliError(f"补译条号必须 ≥ 1：{idx}")
        after = str(entry.get("after") or "")
        if not after.strip():
            raise CliError(f"第 {idx} 条补译译文不能为空")
        normalized.append(
            {
                "i": idx,
                "before": str(entry.get("before") or ""),
                "after": after,
            }
        )

    lang = str(args.lang or "").strip()
    if not lang:
        raise CliError("必须指定目标语种 --lang")

    apply_now = bool(args.apply)
    if not apply_now:
        payload: dict = {
            "lang": lang,
            "applied": False,
            "count": len(normalized),
            "indices": [item["i"] for item in normalized],
            "next": "试运行校验通过；添加 `--apply` 即可自动打检查点并回填补译。",
        }
        if args.json:
            _json_out(payload)
            return payload
        print(f"补译预检  {lang} · {len(normalized)} 条（条号 {payload['indices'][:12]}）")
        print(payload["next"])
        return payload

    auto_checkpoint(client, f"补译 {lang} 译文前")
    res = client.post("/api/translations/gap", {"lang": lang, "items": normalized})
    payload = {
        "lang": lang,
        "applied": True,
        "applied_count": res.get("applied", len(normalized)),
        "changed": res.get("changed", 0),
        "kept": res.get("kept", 0),
        "kept_empty": res.get("kept_empty", 0),
        "pending": res.get("pending", 0),
        "count": res.get("count", 0),
    }
    if args.json:
        _json_out(payload)
        return payload
    print(
        f"补译已应用  {lang}  ·  写入 {payload['applied_count']} 条"
        f"（改动 {payload['changed']} 处 · 剩余待译 {payload['pending']} 条）"
    )
    return payload


_EAR_ATTEMPT_MARKERS = (
    "multimodal-ear",
    "multimodal_ear",
    "audio-ear",
    "audio_ear",
    "tier3",
    "client:view_file",
    "listen-wav",
)


def _has_ear_attempt(attempts: list) -> bool:
    for item in attempts:
        if isinstance(item, dict):
            blob = json.dumps(item, ensure_ascii=False).lower()
        else:
            blob = str(item or "").lower()
        if any(marker in blob for marker in _EAR_ATTEMPT_MARKERS):
            return True
    return False


def _has_rescue_attempt(attempts: list) -> bool:
    for item in attempts:
        if isinstance(item, dict):
            blob = json.dumps(item, ensure_ascii=False).lower()
        else:
            blob = str(item or "").lower()
        if "rescue" in blob:
            return True
    return False


def cmd_handoff(client: Client, args) -> dict:
    action = args.handoff_action
    if action == "add":
        batch_file = str(getattr(args, "file", None) or "").strip()
        if batch_file:
            path = Path(batch_file).expanduser()
            if not path.is_file():
                raise CliError(f"找不到批量交接文件：{path}")
            try:
                raw_data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise CliError(f"读取批量交接 JSON 失败：{exc}") from exc
            raw_items = raw_data.get("items") if isinstance(raw_data, dict) else raw_data
            if not isinstance(raw_items, list):
                raise CliError("批量交接 JSON 必须为数组或包含 items 数组的对象")
            entries: list[dict] = []
            for idx, entry in enumerate(raw_items, start=1):
                if not isinstance(entry, dict):
                    raise CliError(f"第 {idx} 项不是对象")
                raw_s = entry.get("start") if "start" in entry else entry.get("from")
                raw_e = entry.get("end") if "end" in entry else entry.get("to")
                if raw_s is None or raw_e is None:
                    raise CliError(f"第 {idx} 项缺少 start/from 或 end/to")
                try:
                    s0 = _parse_handoff_time(raw_s)
                    s1 = _parse_handoff_time(raw_e)
                except argparse.ArgumentTypeError as exc:
                    raise CliError(f"第 {idx} 项时间码无效：{exc}") from exc
                if s0 < 0 or s1 <= s0:
                    raise CliError(f"第 {idx} 项时间区间不合法：{s0} → {s1}")
                tried = entry.get("tried_attempts") if "tried_attempts" in entry else entry.get("tried")
                tried_list = list(tried) if isinstance(tried, list) else ([str(tried)] if tried else [])
                entries.append(
                    {
                        "start": s0,
                        "end": s1,
                        "reason": str(entry.get("reason") or "").strip(),
                        "tried_attempts": tried_list,
                        "raw_dbfs": entry.get("raw_dbfs"),
                        "vocals_dbfs": entry.get("vocals_dbfs"),
                    }
                )
            if not client.is_sensitive() and not bool(getattr(args, "skip_ear", False)):
                missing_rows = [
                    str(idx)
                    for idx, e in enumerate(entries, start=1)
                    if not _has_ear_attempt(e.get("tried_attempts") or [])
                ]
                if missing_rows:
                    raise CliError(
                        f"Standard 模式下登记 handoff 前须先完成多模态原声试听（第 {', '.join(missing_rows)} 项缺少多模态原声试听记录，"
                        "--tried 需含 multimodal-ear(...)）；请先执行 kikusub rescue --from-job <id> --export-track <ID>"
                        " --out <GEMINI_WORKSPACE_DIR>/clip.wav 并用 client:view_file 试听返回的 export.exported_path。"
                        "若当前为纯文本 Agent 无法读音频，请显式加 --skip-ear 跳过。",
                        error_code="HANDOFF_EAR_REQUIRED",
                    )
            payload = client.post("/api/handoff/batch", {"items": entries})
            audio_channels = try_session_audio_channels(client)
            if audio_channels and audio_channels >= 2 and any(
                not _has_rescue_attempt(e.get("tried_attempts") or []) for e in entries
            ):
                payload["audio_channels"] = audio_channels
                payload["suggest_rescue"] = True
                payload["warning"] = (
                    f"当前媒体为 {audio_channels} 声道，批量交接中存在未记录 rescue 拆声道的区间；"
                    "建议先跑 kikusub rescue 核实 L/R 单声道后再交接人耳"
                )
            if args.json:
                _json_out(payload)
                return payload
            print(
                f"已批量登记人耳交接 {payload.get('added', 0)} 处"
                f"  ·  待核 {payload.get('pending', 0)} 条"
                f"  ·  联动消项 QA {payload.get('qa_synced', 0)} 条"
            )
            if payload.get("warning"):
                print(f"⚠ 提示    {payload['warning']}")
            return payload

        if args.start is None or args.end is None:
            raise CliError("请提供 --from 与 --to，或使用 --file 批量导入 JSON")
        s0 = float(args.start)
        s1 = float(args.end)
        if s0 < 0 or s1 <= s0:
            raise CliError(f"时间区间不合法：{s0} → {s1}")
        attempts: list = []
        for raw in args.tried or []:
            text = str(raw or "").strip()
            if not text:
                continue
            if text.startswith("{"):
                try:
                    parsed = json.loads(text)
                    if isinstance(parsed, dict):
                        attempts.append(parsed)
                        continue
                except ValueError:
                    pass
            attempts.append(text)
        body: dict = {
            "start": s0,
            "end": s1,
            "reason": str(args.reason or "").strip(),
            "tried_attempts": attempts,
            "raw_dbfs": args.raw_dbfs,
            "vocals_dbfs": args.vocals_dbfs,
        }
        if not client.is_sensitive() and not bool(getattr(args, "skip_ear", False)):
            if not _has_ear_attempt(attempts):
                raise CliError(
                    "Standard 模式下登记 handoff 前须先完成多模态原声试听（--tried 需含 multimodal-ear(...)）；"
                    "请先执行 kikusub rescue --from-job <id> --export-track <ID> --out <GEMINI_WORKSPACE_DIR>/clip.wav"
                    " 并用 client:view_file 试听返回的 export.exported_path。若当前为纯文本 Agent 无法读音频，请显式加 --skip-ear 跳过。",
                    error_code="HANDOFF_EAR_REQUIRED",
                )
        payload = client.post("/api/handoff", body)
        audio_channels = try_session_audio_channels(client)
        if audio_channels and audio_channels >= 2 and not _has_rescue_attempt(attempts):
            payload["audio_channels"] = audio_channels
            payload["suggest_rescue"] = True
            payload["warning"] = (
                f"当前媒体为 {audio_channels} 声道，登记人耳交接前尚未记录 rescue 拆声道尝试；"
                f"建议先跑 kikusub rescue --from {s0:.1f} --to {s1:.1f} 核实 L/R 单声道"
            )
        if args.json:
            _json_out(payload)
            return payload
        item = payload.get("item") or {}
        print(
            f"已登记人耳交接  #{item.get('id')}  {_tc(s0)} → {_tc(s1)}"
            f"  ·  待核 {payload.get('pending', 0)} 条  ·  {item.get('reason') or ''}"
        )
        if payload.get("warning"):
            print(f"⚠ 提示    {payload['warning']}")
        return payload

    if action == "list":
        status_key = str(args.status or "all").strip().lower()
        params: dict[str, str] = {"status": status_key}
        if getattr(args, "chapter", ""):
            params["chapter"] = str(args.chapter).strip()
        if getattr(args, "start", None) is not None:
            params["start"] = f"{float(args.start):.3f}"
        if getattr(args, "end", None) is not None:
            params["end"] = f"{float(args.end):.3f}"
        if bool(getattr(args, "all_scopes", False)):
            params["all_scopes"] = "1"
        query = urllib.parse.urlencode(params)
        payload = client.get(f"/api/handoff?{query}")
        if args.json:
            _json_out(payload)
            return payload
        items = payload.get("items") or []
        scope_tag = ""
        if isinstance(payload.get("scope"), dict) and payload["scope"].get("label"):
            scope_tag = f"  ·  作用域「{payload['scope']['label']}」"
        print(
            f"人耳交接队列{scope_tag}  待核 {payload.get('pending', 0)} / 已解决 {payload.get('resolved', 0)}"
            f"（当前 {payload.get('total', 0)} 条 / 整片累计 {payload.get('total_all', payload.get('total', 0))} 条）"
        )
        if not items:
            print("队列为空")
            return payload
        rows = []
        for item in items:
            tried_cnt = len(item.get("tried_attempts") or [])
            range_str = item.get("range_tc") or f"{_tc(float(item.get('start') or 0))}–{_tc(float(item.get('end') or 0))}"
            between = (item.get("between_cues") or {}).get("label") or "—"
            rows.append(
                [
                    str(item.get("id") or ""),
                    str(item.get("status") or ""),
                    range_str,
                    between,
                    _db(item.get("raw_dbfs")),
                    f"{tried_cnt} 次",
                    str(item.get("reason") or ""),
                ]
            )
        print(
            table(
                ["ID", "状态", "时间窗", "定位", "raw dBFS", "已试", "原因"],
                rows,
                max_widths=[10, 8, 15, 22, 9, 6, 44],
            )
        )
        return payload

    if action == "resolve":
        item_id = str(args.id or "").strip()
        if not item_id:
            raise CliError("请提供交接条目 ID")
        target_status = "pending" if bool(args.reopen) else "resolved"
        body = {"status": target_status}
        if args.note is not None:
            body["resolution"] = str(args.note).strip()
        payload = client.patch(f"/api/handoff/{urllib.parse.quote(item_id, safe='')}", body)
        if args.json:
            _json_out(payload)
            return payload
        verb = "已重开" if target_status == "pending" else "已解决"
        print(f"{verb}  #{item_id}（剩余待核 {payload.get('pending', 0)} 条）")
        return payload

    if action == "delete":
        item_id = str(args.id or "").strip()
        if not item_id:
            raise CliError("请提供交接条目 ID")
        payload = client.delete(f"/api/handoff/{urllib.parse.quote(item_id, safe='')}")
        if args.json:
            _json_out(payload)
            return payload
        print(f"已删除  #{item_id}（剩余 {payload.get('total', 0)} 条）")
        return payload

    if action == "clear":
        query = urllib.parse.urlencode({"only_resolved": "1" if args.only_resolved else "0"})
        payload = client.delete(f"/api/handoff?{query}")
        if args.json:
            _json_out(payload)
            return payload
        print(f"已清理  {payload.get('removed', 0)} 条（剩余 {payload.get('total', 0)} 条）")
        return payload

    raise CliError(f"不支持的 handoff 子命令：{action}")


def _write_out_json(out_file: str, payload: dict) -> None:
    if not out_file:
        return
    out_path = Path(out_file).expanduser()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _print_local_batch_result(kind: str, payload: dict) -> dict:
    span = payload.get("range") or {}
    span_str = f"第 {span.get('from', 1)}–{span.get('to', '?')} 条"
    if payload.get("skipped"):
        print(f"本地短批 {kind}  {span_str} · 无需处理（{payload.get('reason') or 'skipped'}）")
        return payload
    reloaded_str = "已重载" if payload.get("reloaded") else "复用已载实例"
    cancel_str = " · [已中断]" if payload.get("cancelled") else ""
    if kind == "anomaly_scan":
        anomalies = payload.get("anomalies") or []
        print(
            f"本地异常巡检  {span_str} · {payload.get('batch_count', 0)} 批 · "
            f"context={payload.get('context_length')}（{reloaded_str}）· "
            f"检出 {len(anomalies)} 处{cancel_str} · {payload.get('elapsed_ms', 0)}ms"
        )
        for item in anomalies:
            print(f"  #{item.get('i')}  [{item.get('severity')}] {item.get('kind')}")
        return payload
    if kind == "structure":
        ops = payload.get("ops") or []
        applied_str = "已自动应用（可 undo）" if payload.get("applied") else "仅预览（未写入）"
        print(
            f"本地结构整理  {span_str} · {payload.get('completed_batches', payload.get('batch_count', 0))}/{payload.get('batch_count', 0)} 窗 · "
            f"操作 {len(ops)} 项（{payload.get('input_count', 0)}→{payload.get('output_count', 0)} 条）· "
            f"context={payload.get('context_length')}（{reloaded_str}）· "
            f"{applied_str}{cancel_str} · {payload.get('elapsed_ms', 0)}ms"
        )
        redacted = bool(payload.get("redacted") or payload.get("sensitive"))
        for op in ops:
            if redacted:
                print(
                    f"  {op.get('index_label')}  [{op.get('op')}]  "
                    f"chars={op.get('char_count_before', 0)}→{op.get('char_count_after', 0)}  [敏感模式已脱敏]"
                )
            else:
                reason = f"（{op.get('reason')}）" if op.get("reason") else ""
                print(f"  {op.get('index_label')}  [{op.get('op')}]  {op.get('after') or '—'}{reason}")
        if payload.get("proposal_path"):
            print(f"  结构提案  {payload['proposal_path']}")
        if payload.get("trace_html"):
            print(f"  交互回放  {payload['trace_html']}")
        return payload
    applied_str = "已自动应用（可 undo）" if payload.get("applied") else "已保存提案（未应用）"
    print(
        f"本地短批 {kind}  {span_str} · {payload.get('completed_batches', payload.get('batch_count', 0))}/{payload.get('batch_count', 0)} 批 · "
        f"变动 {payload.get('changed', 0)}/{payload.get('total_items', 0)} 条 · "
        f"context={payload.get('context_length')}（{reloaded_str}）· "
        f"{applied_str}{cancel_str} · {payload.get('elapsed_ms', 0)}ms"
    )
    if payload.get("proposal_path"):
        print(f"  提案文件  {payload['proposal_path']}")
    if payload.get("trace_html"):
        print(f"  交互回放  {payload['trace_html']}")
    return payload


def cmd_local_llm(client: Client, args) -> dict:
    action = str(getattr(args, "local_llm_action", "") or "").strip()
    base_url = str(getattr(args, "base_url", "") or "").strip()
    model = str(getattr(args, "model", "") or "").strip()

    if action == "wait":
        batch_id = str(getattr(args, "batch_id", "") or "").strip()
        timeout_s = max(0.1, float(getattr(args, "timeout", 1800.0) or 1800.0))
        interval_s = max(0.05, float(getattr(args, "interval", 2.0) or 2.0))
        out_file = str(getattr(args, "out", "") or "").strip()
        quiet = bool(getattr(args, "quiet", False))
        deadline = time.monotonic() + timeout_s
        last_line = ""
        query = f"?{urllib.parse.urlencode({'batch_id': batch_id})}" if batch_id else ""
        while True:
            resp = client.get(f"/api/ai/local-batch/status{query}", timeout=15)
            status = str(resp.get("status") or "idle")
            if status == "done":
                last = resp.get("last") or {}
                result = last.get("result") or {}
                kind = str(last.get("kind") or result.get("kind") or "polish")
                _write_out_json(out_file, result)
                if args.json:
                    _json_out(result)
                    return result
                return _print_local_batch_result(kind, result)
            if status == "error":
                last = resp.get("last") or {}
                raise CliError(str(last.get("error") or "本地批处理失败"))
            if status == "idle":
                raise CliError(f"未找到运行中或已完成的本地批处理任务（batch_id={batch_id or '—'}）")
            if not quiet:
                active = resp.get("active") or {}
                done_b = int(active.get("done_batches", 0) or 0)
                total_b = int(active.get("total_batches", 0) or 0)
                stage = str(active.get("stage") or "进行中")
                eta_s = active.get("eta_s")
                eta_note = f"  ETA {float(eta_s):.0f}s" if isinstance(eta_s, (int, float)) else ""
                line = f"[{done_b}/{total_b}] {stage}{eta_note}"
                if line != last_line:
                    print(line, file=sys.stderr, flush=True)
                    last_line = line
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise CliError(f"等待本地批处理超时（{timeout_s:.0f}s，batch_id={batch_id or '—'}）")
            time.sleep(min(interval_s, remaining))

    if action == "cancel":
        payload = client.post("/api/ai/local-batch/cancel", {}, timeout=15)
        if args.json:
            _json_out(payload)
            return payload
        if payload.get("cancelled"):
            print(
                f"已发送取消信号  {payload.get('kind')}（{payload.get('stage') or '进行中'}，"
                f"已完成 {payload.get('done_batches', 0)}/{payload.get('total_batches', 0)} 批）"
            )
        else:
            print("当前没有正在运行的本地短批任务")
        return payload

    if action == "status":
        params: dict[str, str] = {}
        if base_url:
            params["base_url"] = base_url
        if model:
            params["model"] = model
        query = f"?{urllib.parse.urlencode(params)}" if params else ""
        payload = client.get(f"/api/ai/local-model/status{query}", timeout=15)
        if args.json:
            _json_out(payload)
            return payload
        if not payload.get("available"):
            reason = payload.get("error") or payload.get("reason") or "不可用"
            print(f"本地模型  不可用（{reason}）")
            return payload
        state = "已加载" if payload.get("loaded") else "未加载"
        ctx = payload.get("context_length")
        max_ctx = payload.get("max_context_length")
        ctx_str = f"context={ctx}" if ctx else "context=—"
        if max_ctx:
            ctx_str += f" / max={max_ctx}"
        vis = payload.get("vision")
        vis_str = "视觉=支持" if vis is True else ("视觉=不支持（缺 mmproj）" if vis is False else "视觉=未知")
        print(f"本地模型  {payload.get('model') or '—'}  ·  {state}  ·  {ctx_str}  ·  {vis_str}")
        return payload

    if action == "traces":
        limit = max(1, int(getattr(args, "limit", 30) or 30))
        payload = client.get(f"/api/ai/local-traces?limit={limit}", timeout=15)
        if args.json:
            _json_out(payload)
            return payload
        print(
            f"本地模型交互留痕  共 {payload.get('total_sessions', 0)} 个场次  ·  总览页 {payload.get('index_html') or '—'}"
        )
        for sess in payload.get("sessions") or []:
            print(f"  {sess.get('name')}  ({sess.get('count', 0)} 次调用)  {sess.get('html_path')}")
        return payload

    if action == "load":
        body: dict = {"context": int(args.context)}
        if base_url:
            body["base_url"] = base_url
        if model:
            body["model"] = model
        payload = client.post("/api/ai/local-model/load", body, timeout=240)
        if args.json:
            _json_out(payload)
            return payload
        verb = "已重载" if payload.get("reloaded") else "已在目标档位（无需重载）"
        extra = ""
        if payload.get("load_time_seconds") is not None:
            extra = f" · {float(payload['load_time_seconds']):.1f}s"
        print(
            f"本地模型  {payload.get('model') or '—'}  ·  {verb}  ·  context={payload.get('context_length')}{extra}"
        )
        return payload

    if action == "vision":
        start = float(args.start)
        end = float(args.end)
        if end <= start:
            raise CliError(f"时间区间不合法：{start} – {end}")
        body = {
            "start": start,
            "end": end,
            "frames": int(args.frames),
            "question_kind": str(args.kind or "speech_check"),
            "max_width": int(args.max_width),
            "ensure_context": bool(getattr(args, "ensure_context", False)),
        }
        if base_url:
            body["base_url"] = base_url
        if model:
            body["model"] = model
        payload = client.post("/api/ai/local-vision", body, timeout=180)
        if args.json:
            _json_out(payload)
            return payload
        print(
            f"本地视觉  {_tc(start)}–{_tc(end)}（{payload.get('frames', 0)} 帧 · {payload.get('question_kind')}）"
            f"  ·  模型 {payload.get('model') or '—'}  ·  {payload.get('elapsed_ms', 0)}ms"
        )
        print(
            f"  mouth_moving={payload.get('mouth_moving')}  "
            f"speech_likely={payload.get('speech_likely')}  "
            f"scene_changed={payload.get('scene_changed')}  "
            f"speaker_switched={payload.get('speaker_switched')}  "
            f"confidence={payload.get('confidence')}"
        )
        if payload.get("has_onscreen_text"):
            frames_hint = payload.get("text_frames") or []
            frames_note = f"  text_frames={frames_hint}" if frames_hint else ""
            if payload.get("sensitive") or not payload.get("onscreen_text"):
                print(f"  onscreen_text=（敏感模式已脱敏）{frames_note}")
            else:
                print(f"  onscreen_text={payload.get('onscreen_text')}{frames_note}")
        if payload.get("ocr_recommended"):
            print(
                f"  ocr_recommended=True  →  kikusub local-llm vision-ocr "
                f"--from {_tc(start)} --to {_tc(end)} --apply"
            )
        return payload

    if action == "vision-ocr":
        start = float(args.start)
        end = float(args.end)
        if end <= start:
            raise CliError(f"时间区间不合法：{start} – {end}")
        body = {
            "start": start,
            "end": end,
            "apply": bool(getattr(args, "apply", False)),
            "prefix": str(getattr(args, "prefix", "") or ""),
            "max_vlm_calls": int(getattr(args, "max_vlm_calls", 0)),
            "replace_empty_cues": not bool(getattr(args, "no_replace_empty", False)),
            "allow_vision_only_fallback": not bool(getattr(args, "no_vision_fallback", False)),
            "max_edge": int(getattr(args, "max_edge", 1280)),
            "step_s": float(getattr(args, "step_s", 0.5)),
            "resolve_handoff": not bool(getattr(args, "no_resolve_handoff", False)),
            "handoff_id": str(getattr(args, "handoff_id", "") or ""),
            "ensure_context": bool(getattr(args, "ensure_context", False)),
        }
        if base_url:
            body["base_url"] = base_url
        if model:
            body["model"] = model
        payload = client.post("/api/ai/local-vision/ocr", body, timeout=300)
        redacted = bool(payload.get("redacted") or payload.get("sensitive"))
        if redacted and isinstance(payload.get("segments"), list):
            # 纵深防御：敏感模式下 CLI 侧也绝不向外输出 text / lines 字段
            safe_segs = []
            for seg in payload["segments"]:
                if isinstance(seg, dict):
                    safe_segs.append(
                        {k: v for k, v in seg.items() if k not in ("text", "lines", "raw_text")}
                    )
            payload = {**payload, "segments": safe_segs}
        if args.json:
            _json_out(payload)
            return payload
        applied_tag = f"已入轨 {payload.get('inserted', 0)} 条" if payload.get("applied") else "仅预览（未写入）"
        print(
            f"视觉画面文字  {_tc(start)}–{_tc(end)}（{payload.get('mode') or '—'} · "
            f"发现 {payload.get('found', 0)} 条 · {applied_tag} · "
            f"VLM {payload.get('vlm_calls', 0)} 次 · {payload.get('elapsed_ms', 0)}ms）"
        )
        if payload.get("vision_runs"):
            print(f"  Apple Vision 切出 {payload.get('vision_runs')} 段文字卡")
        if payload.get("replaced_empty_cues"):
            print(f"  已原地替换空占位字幕块：{payload.get('replaced_empty_cues')} 个")
        if payload.get("truncated_by_budget"):
            print("  ⚠ 已达单次 VLM 调用上限，后半段文字卡未精校（缩小区间可补提）")
        if payload.get("vlm_verified") is False:
            print("  ⚠ 未经本机多模态模型精校（Apple Vision 多帧共识直接出条）")
        if payload.get("handoff_resolved"):
            print(f"  已自动消化人耳交接：{payload.get('handoff_resolved')} 项")
        for seg in payload.get("segments") or []:
            tc_label = seg.get("range_tc") or f"{_tc(float(seg.get('start', 0)))}–{_tc(float(seg.get('end', 0)))}"
            idx_tag = f"  #{seg['cue_index']}" if seg.get("cue_index") else ""
            meta_tag = f"[{seg.get('text_kind', 'none')}/{seg.get('language', 'unknown')}]"
            if redacted:
                print(
                    f"  {tc_label}{idx_tag}  {meta_tag}  "
                    f"{seg.get('char_count', 0)} 字 / {seg.get('line_count', 0)} 行  "
                    f"conf={seg.get('confidence', 0)}  [敏感模式已脱敏]"
                )
            else:
                print(f"  {tc_label}{idx_tag}  {meta_tag}  {seg.get('text', '')}")
        return payload

    if action == "arbitrate":
        indices = [int(i) for i in (args.indices or [])]
        if not indices:
            raise CliError("至少提供一个字幕条号")
        body = {
            "kind": "arbitrate",
            "indices": indices,
            "lang": str(args.lang or "ja"),
            "hint": str(getattr(args, "hint", "") or ""),
            "dual": True,
            "auto_apply": bool(getattr(args, "apply", False)),
            "checkpoint_label": str(getattr(args, "label", "") or ""),
            "chapter": str(getattr(args, "chapter", "") or "").strip(),
            "all_scopes": bool(getattr(args, "all_scopes", False)),
            "force_overwrite": bool(getattr(args, "force_overwrite", False)),
        }
        if getattr(args, "from_time", None) is not None:
            body["from_time"] = float(args.from_time)
        if getattr(args, "to_time", None) is not None:
            body["to_time"] = float(args.to_time)
        if getattr(args, "context", None) is not None:
            body["context"] = int(args.context)
        if base_url:
            body["base_url"] = base_url
        if model:
            body["model"] = model
        payload = client.post("/api/ai/local-batch", body, timeout=JOB_TIMEOUT)
        if args.json:
            _json_out(payload)
            return payload
        applied_tag = "已应用" if payload.get("applied") else "仅预览（未写入）"
        print(
            f"本地仲裁  共 {payload.get('total_items', 0)} 条 · 变动 {payload.get('changed', 0)} 条 · "
            f"context={payload.get('context_length')} · {applied_tag} · {payload.get('elapsed_ms', 0)}ms"
        )
        redacted = bool(payload.get("redacted") or payload.get("sensitive"))
        for row in payload.get("items") or []:
            if redacted:
                print(
                    f"  #{row.get('i')}  changed={row.get('changed')}  "
                    f"chars={row.get('char_count_before', 0)}→{row.get('char_count_after', 0)}  [敏感模式已脱敏]"
                )
            else:
                flag = "✎" if row.get("changed") else "="
                note = f"（{row['note']}）" if row.get("note") else ""
                print(f"  #{row.get('i')} {flag} {row.get('after', '')}{note}")
        return payload

    if action in ("polish", "translate", "anomaly-scan", "structure"):
        kind = "anomaly_scan" if action == "anomaly-scan" else action
        default_bs = 18 if kind == "structure" else (15 if kind == "anomaly_scan" else 12)
        body = {
            "kind": kind,
            "from_index": getattr(args, "start", None),
            "to_index": getattr(args, "end", None),
            "chapter": str(getattr(args, "chapter", "") or "").strip(),
            "all_scopes": bool(getattr(args, "all_scopes", False)),
            "force_overwrite": bool(getattr(args, "force_overwrite", False)),
            "batch_size": int(getattr(args, "batch_size", default_bs) or default_bs),
            "save_proposal": not bool(getattr(args, "no_save", False)),
            "auto_apply": bool(getattr(args, "apply", False)),
            "save_partial_on_cancel": not bool(getattr(args, "no_partial_save", False)),
            "checkpoint_label": str(getattr(args, "label", "") or ""),
        }
        if getattr(args, "from_time", None) is not None:
            body["from_time"] = float(args.from_time)
        if getattr(args, "to_time", None) is not None:
            body["to_time"] = float(args.to_time)
        if getattr(args, "context", None) is not None:
            body["context"] = int(args.context)
        parsed_indices = _parse_indices_spec(getattr(args, "indices", None))
        if parsed_indices:
            body["indices"] = parsed_indices
        if kind == "polish":
            body["lang"] = str(getattr(args, "lang", "ja") or "ja")
            body["dual"] = bool(getattr(args, "dual", False))
            if bool(getattr(args, "from_anomalies", False)):
                body["from_anomalies"] = True
        elif kind == "translate":
            body["dst_lang"] = str(getattr(args, "lang", "") or "")
            body["lang"] = str(getattr(args, "src_lang", "ja") or "ja")
            if bool(getattr(args, "only_missing", False)):
                body["only_missing"] = True
            if bool(getattr(args, "only_stale", False)):
                body["only_stale"] = True
        elif kind == "structure":
            body["lang"] = str(getattr(args, "lang", "ja") or "ja")
            if bool(getattr(args, "full", False)):
                body["scan_all"] = True
        if base_url:
            body["base_url"] = base_url
        if model:
            body["model"] = model
        run_async = bool(getattr(args, "run_async", False))
        out_file = str(getattr(args, "out", "") or "").strip()
        if run_async:
            body["async_mode"] = True
            payload = client.post("/api/ai/local-batch", body, timeout=30)
            batch_id = str(payload.get("batch_id") or "")
            next_cmd = f"kikusub local-llm wait {batch_id} --json".strip()
            payload = {**payload, "next_cmd": next_cmd}
            _write_out_json(out_file, payload)
            if args.json:
                _json_out(payload)
                return payload
            print(f"已提交异步本地短批 {kind}  batch_id={batch_id}  →  {next_cmd}")
            return payload
        payload = client.post("/api/ai/local-batch", body, timeout=JOB_TIMEOUT)
        _write_out_json(out_file, payload)
        if args.json:
            _json_out(payload)
            return payload
        return _print_local_batch_result(kind, payload)

    raise CliError(f"未知的 local-llm 子命令：{action}")


def cmd_structure_check(client: Client, args) -> dict:
    params: dict[str, str] = {}
    if getattr(args, "chapter", ""):
        params["chapter"] = str(args.chapter).strip()
    if getattr(args, "from_time", None) is not None:
        params["start"] = f"{float(args.from_time):.3f}"
    if getattr(args, "to_time", None) is not None:
        params["end"] = f"{float(args.to_time):.3f}"
    if getattr(args, "start", None) is not None:
        params["from_index"] = str(int(args.start))
    if getattr(args, "end", None) is not None:
        params["to_index"] = str(int(args.end))
    if bool(getattr(args, "all_scopes", False)):
        params["all_scopes"] = "1"
    if getattr(args, "batch_size", None) is not None:
        params["batch_size"] = str(int(args.batch_size))
    query = f"?{urllib.parse.urlencode(params)}" if params else ""
    payload = client.get(f"/api/ai/structure/check{query}", timeout=30)
    if args.json:
        _json_out(payload)
        return payload
    span = payload.get("range") or {}
    counts = payload.get("counts") or {}
    print(
        f"结构快速体检  第 {span.get('from', 0)}–{span.get('to', 0)} 条（共 {payload.get('total_cues', 0)} 条）· "
        f"检出 {payload.get('issue_count', 0)} 处"
        f"（zero_gap_fragment={counts.get('zero_gap_fragment', 0)}, "
        f"adjacent_dup={counts.get('adjacent_dup', 0)}, "
        f"sliver_cue={counts.get('sliver_cue', 0)}）"
    )
    issues = payload.get("issues") or []
    if not issues:
        print("未检出可疑结构碎片，可直接跳过 local-llm structure。")
        return payload
    rows = []
    for item in issues:
        idxs = item.get("indices") or []
        idx_str = f"#{idxs[0]}–#{idxs[-1]}" if len(idxs) > 1 else f"#{idxs[0]}"
        gap_v = item.get("gap")
        gap_str = f"{float(gap_v):.3f}s" if gap_v is not None else "—"
        rows.append(
            [
                idx_str,
                str(item.get("kind") or ""),
                str(item.get("reason_code") or ""),
                f"{float(item.get('duration') or 0):.2f}s",
                gap_str,
                ",".join(str(c) for c in (item.get("char_counts") or [])),
            ]
        )
    print(table(["条号", "类型", "原因码", "时长", "间隙", "字数"], rows))
    return payload


def cmd_anki(client: Client, args) -> dict:
    action = str(getattr(args, "anki_action", "") or "").strip()
    if action == "status":
        payload = client.get("/api/anki/status")
        if args.json:
            _json_out(payload)
        else:
            print(f"AnkiConnect：{'已连接' if payload.get('connected') else '未连接'}（{payload.get('url') or '—'}）")
        return payload
    if action == "push":
        body: dict = {
            "deck_name": str(args.deck),
            "model_name": str(getattr(args, "model", "Basic") or "Basic"),
            "allow_duplicate": bool(getattr(args, "allow_duplicate", False)),
            "all_cards": bool(getattr(args, "all", False)),
            "card_ids": list(getattr(args, "ids", None) or []),
        }
        if getattr(args, "url", ""):
            body["url"] = str(args.url)
        payload = client.post("/api/anki/push", body)
        if args.json:
            _json_out(payload)
        else:
            print(f"Anki 推送完成：新增 {payload.get('added', 0)} / 跳过 {payload.get('skipped', 0)} / 失败 {len(payload.get('failed') or [])}")
        return payload
    raise CliError(f"未知的 anki 子命令：{action}")


def cmd_relay(client: Client, args) -> dict:
    action = str(getattr(args, "relay_action", "") or "").strip()

    if action == "export":
        out_dir = str(Path(args.out).expanduser().resolve())
        body: dict = {
            "kind": str(args.kind),
            "lang": str(getattr(args, "lang", "") or ""),
            "src_lang": str(getattr(args, "src_lang", "ja") or "ja"),
            "mode": "dual" if bool(getattr(args, "dual", False)) else "single",
            "out_dir": out_dir,
            "by_chapters": bool(getattr(args, "by_chapters", False)),
            "batch_size": int(getattr(args, "batch_size", 150) or 150),
            "from_index": getattr(args, "start", None),
            "to_index": getattr(args, "end", None),
        }
        payload = client.post("/api/ai/relay/export", body, timeout=60)
        if args.json:
            _json_out(payload)
            return payload
        span = payload.get("range") or {}
        print(
            f"已导出人工外带中转包  {payload.get('dir')}\n"
            f"  类型 {payload.get('kind')}"
            f"{(' · ' + payload['lang']) if payload.get('lang') else ''}  ·  "
            f"第 {span.get('from', 1)}–{span.get('to', '?')} 条（共 {payload.get('scope_count', 0)} 条）  ·  "
            f"共 {payload.get('batch_count', 0)} 批"
        )
        for batch in payload.get("batches") or []:
            print(
                f"  [{batch['index']:02d}] {batch['input_file']} → {batch['output_file']}  "
                f"(#{batch['from']}–#{batch['to']}, {batch['count']} 条 · {batch.get('label') or ''})"
            )
        print(
            f"请将各 batch-XX-input.txt 粘贴到外部平台处理并填回对应 batch-XX-output.txt，"
            f"完成后运行：\n  kikusub relay import --dir \"{payload.get('dir')}\" --apply"
        )
        return payload

    if action == "import":
        relay_dir = str(Path(args.dir).expanduser().resolve())
        body = {
            "dir": relay_dir,
            "save_proposal": not bool(getattr(args, "no_save", False)),
            "apply": bool(getattr(args, "apply", False)),
            "checkpoint_label": str(getattr(args, "label", "") or ""),
        }
        payload = client.post("/api/ai/relay/import", body, timeout=120)
        if args.json:
            _json_out(payload)
            return payload
        span = payload.get("range") or {}
        applied_str = (
            f"已打检查点并一步应用（变动 {payload.get('applied_changed', 0)} 条，可 undo）"
            if payload.get("applied")
            else "已校验并落标准提案（未应用，可加 --apply 直接生效）"
        )
        print(
            f"中转包导入成功  {payload.get('kind')}"
            f"{(' · ' + payload['lang']) if payload.get('lang') else ''}  ·  "
            f"{payload.get('batch_count', 0)} 批 · 第 {span.get('from', 1)}–{span.get('to', '?')} 条"
            f"（共 {payload.get('total_items', 0)} 条）\n"
            f"  状态  {applied_str}"
        )
        if payload.get("proposal_path"):
            print(f"  提案  {payload['proposal_path']}")
        for warn in payload.get("warnings") or []:
            print(f"  提醒  {warn}")
        return payload

    raise CliError(f"未知的 relay 子命令：{action}")


def cmd_glossary(client: Client, args) -> dict:
    action = str(getattr(args, "glossary_action", "") or "").strip()
    sensitive = client.is_sensitive()

    if action == "list":
        data = client.get("/api/glossary")
        entries = list(data.get("entries") or [])
        entities_list = list(data.get("entities") or [])
        missing_canonicals: list[str] = []
        if entities_list:
            for item in entities_list:
                if not isinstance(item, dict):
                    continue
                if not str(item.get("target") or "").strip():
                    c = str(item.get("canonical") or "").strip()
                    if c:
                        missing_canonicals.append(c)
        else:
            for item in entries:
                if not isinstance(item, dict):
                    continue
                if not str(item.get("dst") or "").strip():
                    c = str(item.get("src") or "").strip()
                    if c:
                        missing_canonicals.append(c)
        missing_target_count = len(missing_canonicals)
        warning_msg = "存在未译词条，请先补齐或向用户确认" if missing_target_count > 0 else ""

        out_arg = str(getattr(args, "out", "") or "").strip()
        out_file = ""
        if out_arg:
            out_path = Path(out_arg).expanduser().resolve()
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(
                    {
                        "entries": entries,
                        "count": len(entries),
                        "media_path": data.get("media_path") or "",
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            out_file = str(out_path)

        if sensitive:
            payload: dict = {
                "count": len(entries),
                "media_path": data.get("media_path") or "",
                "missing_target_count": missing_target_count,
                **({"warning": warning_msg} if warning_msg else {}),
                "mode": "sensitive",
                "redacted": True,
            }
            if out_file:
                payload["out_file"] = out_file
        else:
            payload = {
                **data,
                "missing_target_count": missing_target_count,
                "missing_target_canonicals": missing_canonicals,
                **({"warning": warning_msg} if warning_msg else {}),
            }
            if out_file:
                payload["out_file"] = out_file

        if args.json:
            _json_out(payload)
            return payload
        if sensitive:
            print(f"专名词表  共 {len(entries)} 条  ·  [敏感脱敏]")
            if warning_msg:
                print(f"提醒      {warning_msg}（共 {missing_target_count} 条）")
            if out_file:
                print(f"已导出    {out_file}（敏感词条未回显到终端）")
            else:
                print("提示      敏感模式下不回显词条正文；如需本地读写请传 --out <file> / set --file <file>")
            return payload
        if not entries and not entities_list:
            print("专名词表为空")
            if out_file:
                print(f"已导出    {out_file}")
            return payload
        if entities_list:
            rows = [
                [
                    str(item.get("canonical") or ""),
                    str(item.get("target") or "—"),
                    ", ".join(str(a) for a in (item.get("aliases") or []) if str(a).strip()) or "—",
                    str(item.get("note") or ""),
                ]
                for item in entities_list
            ]
            print(table(["规范原文", "固定译名", "纠错别名", "备注"], rows, max_widths=[24, 24, 28, 32]))
            print(f"\n共 {len(entities_list)} 条词表")
        else:
            rows = [
                [str(item.get("src") or ""), str(item.get("dst") or ""), str(item.get("note") or "")]
                for item in entries
            ]
            print(table(["原文", "指定写法/译法", "备注"], rows, max_widths=[28, 28, 36]))
            print(f"\n共 {len(entries)} 条词表")
        if warning_msg:
            print(f"提醒      {warning_msg}（共 {missing_target_count} 条：{', '.join(missing_canonicals[:8])}）")
        if out_file:
            print(f"已导出    {out_file}")
        return payload

    if action == "add":
        if sensitive:
            raise CliError(
                "敏感隔离模式（sensitive）禁止在命令行参数中明文传敏感词条，"
                "请改用 `kikusub glossary set --file <json>` 本地文件导入"
            )
        explicit_canonical = str(getattr(args, "canonical", "") or "").strip()
        explicit_target = str(getattr(args, "target", "") or "").strip()
        alias_only = bool(getattr(args, "alias_only", False))
        src = str(getattr(args, "src", "") or "").strip()
        dst = str(getattr(args, "dst", "") or "").strip()
        note = str(getattr(args, "note", "") or "").strip()
        raw_alias_list = list(getattr(args, "alias", None) or [])

        if explicit_canonical and (src or dst):
            raise CliError("使用 --canonical 时请勿同时传位置参数 src/dst，以免语义歧义")
        if explicit_canonical:
            mode = "explicit"
            primary_key = explicit_canonical
            extra_aliases = [
                tok
                for tok in (str(a or "").strip() for a in raw_alias_list)
                if tok and tok != explicit_canonical
            ]
            extra_aliases = list(dict.fromkeys(extra_aliases))
        else:
            if not src or not dst:
                raise CliError("词条的原文（src）与指定写法/译法（dst）均不能为空（或显式传 --canonical）")
            mode = "positional"
            primary_key = src
            extra_aliases = [
                tok
                for tok in (str(a or "").strip() for a in raw_alias_list)
                if tok and tok != src
            ]
            extra_aliases = list(dict.fromkeys(extra_aliases))

        current = client.get("/api/glossary")
        cur_scope = str(current.get("scope") or "").strip()
        written_entity: dict | None = None
        needs_target = False
        if "entities" in current:
            entities = [dict(item) for item in (current.get("entities") or []) if isinstance(item, dict)]
            updated = False
            if mode == "explicit":
                for item in entities:
                    if str(item.get("canonical") or "").strip() == explicit_canonical:
                        aliases = [str(a).strip() for a in (item.get("aliases") or []) if str(a).strip()]
                        for a in extra_aliases:
                            if a not in aliases:
                                aliases.append(a)
                        item["aliases"] = aliases
                        if explicit_target:
                            item["target"] = explicit_target
                        if note:
                            item["note"] = note
                        written_entity = item
                        needs_target = not str(item.get("target") or "").strip()
                        updated = True
                        break
                if not updated:
                    written_entity = {
                        "canonical": explicit_canonical,
                        "target": explicit_target,
                        "aliases": extra_aliases,
                        "note": note,
                    }
                    needs_target = not explicit_target
                    entities.append(written_entity)
            elif alias_only:
                target_canon = dst
                for item in entities:
                    if str(item.get("canonical") or "").strip() == target_canon:
                        aliases = [str(a).strip() for a in (item.get("aliases") or []) if str(a).strip()]
                        for a in [src, *extra_aliases]:
                            if a and a != target_canon and a not in aliases:
                                aliases.append(a)
                        item["aliases"] = aliases
                        if note:
                            item["note"] = note
                        written_entity = item
                        needs_target = not str(item.get("target") or "").strip()
                        updated = True
                        break
                if not updated:
                    init_aliases = [a for a in [src, *extra_aliases] if a and a != target_canon]
                    written_entity = {
                        "canonical": target_canon,
                        "target": "",
                        "aliases": init_aliases,
                        "note": note,
                    }
                    needs_target = True
                    entities.append(written_entity)
            elif extra_aliases:
                target_val = "" if src == dst else dst
                for item in entities:
                    if str(item.get("canonical") or "").strip() == src:
                        aliases = [str(a).strip() for a in (item.get("aliases") or []) if str(a).strip()]
                        for a in extra_aliases:
                            if a not in aliases:
                                aliases.append(a)
                        item["aliases"] = aliases
                        if target_val:
                            item["target"] = target_val
                        if note:
                            item["note"] = note
                        written_entity = item
                        needs_target = not str(item.get("target") or "").strip()
                        updated = True
                        break
                if not updated:
                    written_entity = {
                        "canonical": src,
                        "target": target_val,
                        "aliases": extra_aliases,
                        "note": note,
                    }
                    needs_target = not target_val
                    entities.append(written_entity)
            elif src == dst:
                for item in entities:
                    if str(item.get("canonical") or "").strip() == src:
                        if note:
                            item["note"] = note
                        written_entity = item
                        needs_target = not str(item.get("target") or "").strip()
                        updated = True
                        break
                if not updated:
                    written_entity = {
                        "canonical": src,
                        "target": explicit_target,
                        "aliases": [],
                        "note": note,
                    }
                    needs_target = not explicit_target
                    entities.append(written_entity)
            else:
                # 仅保留 existing_dst_target 兼容规则；彻底移除 has_kana_dst 启发式。
                canonicals = {str(item.get("canonical") or "").strip() for item in entities}
                existing_dst_target = (dst in canonicals) and (src not in canonicals)
                if existing_dst_target:
                    for item in entities:
                        if str(item.get("canonical") or "").strip() == dst:
                            aliases = [str(a).strip() for a in (item.get("aliases") or []) if str(a).strip()]
                            if src not in aliases:
                                aliases.append(src)
                            item["aliases"] = aliases
                            if note:
                                item["note"] = note
                            written_entity = item
                            needs_target = not str(item.get("target") or "").strip()
                            updated = True
                            break
                else:
                    for item in entities:
                        if str(item.get("canonical") or "").strip() == src:
                            item["target"] = dst
                            if note:
                                item["note"] = note
                            written_entity = item
                            needs_target = not str(item.get("target") or "").strip()
                            updated = True
                            break
                    if not updated:
                        written_entity = {
                            "canonical": src,
                            "target": dst,
                            "aliases": [],
                            "note": note,
                        }
                        needs_target = False
                        entities.append(written_entity)
            post_body: dict = {"entities": entities}
            if cur_scope:
                post_body["scope"] = cur_scope
            saved = client.post("/api/glossary", post_body)
            count = saved.get("count", len(entities))
        else:
            entries = list(current.get("entries") or [])
            updated = False
            dst_out = explicit_target if mode == "explicit" else dst
            for item in entries:
                if str(item.get("src") or "").strip() == primary_key:
                    item["dst"] = dst_out
                    if note or "note" not in item:
                        item["note"] = note
                    updated = True
                    break
            if not updated:
                entries.append({"src": primary_key, "dst": dst_out, "note": note})
            post_body = {"entries": entries}
            if cur_scope:
                post_body["scope"] = cur_scope
            saved = client.post("/api/glossary", post_body)
            count = saved.get("count", len(entries))
            written_entity = {"canonical": primary_key, "target": dst_out, "aliases": extra_aliases, "note": note}
            needs_target = not dst_out
        payload = {
            **saved,
            "added": not updated,
            "updated": updated,
            "entity": written_entity,
            "needs_target": needs_target,
            "src": primary_key,
            "dst": explicit_target if mode == "explicit" else dst,
            "aliases": extra_aliases,
        }
        if args.json:
            _json_out(payload)
            return payload
        verb = "已更新词条" if updated else "已添加词条"
        alias_suffix = f"（别名：{', '.join(extra_aliases)}）" if extra_aliases else ""
        disp_dst = (written_entity or {}).get("target") or "—"
        print(f"{verb}  {primary_key} → {disp_dst}{alias_suffix}（词表共 {count} 条）")
        return payload

    if action == "set":
        src_path = Path(args.file).expanduser()
        if not src_path.exists():
            raise CliError(f"词表 JSON 文件不存在：{src_path}")
        try:
            raw = json.loads(src_path.read_text(encoding="utf-8-sig"))
        except ValueError as exc:
            raise CliError(f"不是合法的词表 JSON：{src_path}（{exc}）") from exc
        cur_scope = ""
        try:
            current = client.get("/api/glossary")
            if isinstance(current, dict):
                cur_scope = str(current.get("scope") or "").strip()
        except CliError:
            pass

        use_entities = False
        raw_items: list | None = None
        if isinstance(raw, dict):
            if isinstance(raw.get("entities"), list):
                use_entities = True
                raw_items = raw["entities"]
            elif isinstance(raw.get("entries"), list):
                raw_items = raw["entries"]
        elif isinstance(raw, list):
            raw_items = raw
            use_entities = any(isinstance(it, dict) and "canonical" in it for it in raw_items)
        if not isinstance(raw_items, list):
            raise CliError('词表 JSON 需为数组或包含 "entities" / "entries" 数组的对象')

        post_body: dict = {}
        if cur_scope:
            post_body["scope"] = cur_scope
        if use_entities:
            entities_out: list[dict] = []
            for idx, item in enumerate(raw_items, start=1):
                if not isinstance(item, dict):
                    raise CliError(f"第 {idx} 条词表项必须是对象")
                canonical = str(item.get("canonical") or item.get("src") or item.get("source") or "").strip()
                if not canonical:
                    raise CliError(f"第 {idx} 条词表项缺少非空的 canonical")
                row_ent: dict = {
                    "canonical": canonical,
                    "target": str(item.get("target") if item.get("target") is not None else (item.get("dst") or "")).strip(),
                    "aliases": list(item.get("aliases") or []) if isinstance(item.get("aliases"), list) else [],
                    "note": str(item.get("note") or "").strip(),
                }
                for opt_key in ("id", "kind", "reading", "asr_hint"):
                    if opt_key in item:
                        row_ent[opt_key] = item[opt_key]
                entities_out.append(row_ent)
            post_body["entities"] = entities_out
            item_count = len(entities_out)
        else:
            entries: list[dict] = []
            for idx, item in enumerate(raw_items, start=1):
                if not isinstance(item, dict):
                    raise CliError(f"第 {idx} 条词表项必须是对象")
                src = str(item.get("src") or item.get("source") or "").strip()
                dst = str(item.get("dst") or item.get("target") or "").strip()
                note = str(item.get("note") or "").strip()
                if not src or not dst:
                    raise CliError(f"第 {idx} 条词表项缺少非空的 src/dst")
                entries.append({"src": src, "dst": dst, "note": note})
            post_body["entries"] = entries
            item_count = len(entries)
        saved = client.post("/api/glossary", post_body)
        if sensitive:
            payload = {
                "count": saved.get("count", item_count),
                "missing_target_count": int(saved.get("missing_target_count") or 0),
                "media_path": saved.get("media_path") or "",
                "mode": "sensitive",
                "redacted": True,
            }
        else:
            payload = saved
        if args.json:
            _json_out(payload)
            return payload
        tag = " · [敏感脱敏]" if sensitive else ""
        print(f"已更新专名词表  共 {payload.get('count', item_count)} 条{tag}")
        return payload

    if action == "discover":
        data = client.post(
            "/api/glossary/discover",
            {"limit": int(getattr(args, "limit", 40)), "repeat": int(getattr(args, "repeat", 2))},
        )
        anchors = data.get("anchors") or data.get("candidates") or data.get("items") or []
        payload = {"count": len(anchors), "mode": "sensitive", "redacted": True} if sensitive else data
        if args.json:
            _json_out(payload)
        else:
            print(f"冷启动发现候选：{len(anchors)} 项" + (" · [敏感脱敏]" if sensitive else ""))
        return payload

    if action == "scan":
        data = client.post(
            "/api/glossary/scan",
            {
                "threshold": float(getattr(args, "threshold", 0.72)),
                "entity_ids": list(getattr(args, "entity_ids", None) or []),
            },
        )
        payload = {"hit_count": len(data.get("hits") or data.get("items") or []), "mode": "sensitive", "redacted": True} if sensitive else data
        if args.json:
            _json_out(payload)
        else:
            print(f"全片巡检命中：{len(data.get('hits') or data.get('items') or [])} 处" + (" · [敏感脱敏]" if sensitive else ""))
        return payload

    if action == "apply":
        data = client.post(
            "/api/glossary/apply",
            {
                "entity_ids": list(getattr(args, "entity_ids", None) or []),
                "cue_indices": list(getattr(args, "indices", None) or []),
                "replace_targets": not bool(getattr(args, "no_targets", False)),
                "label": str(getattr(args, "label", "") or ""),
            },
        )
        ok = bool(data.get("ok", True))
        rep_src = int(data.get("replaced_source") or 0)
        rep_tgt = int(data.get("replaced_target") or 0)
        changed = (
            (rep_src + rep_tgt)
            if ("replaced_source" in data or "replaced_target" in data)
            else int(data.get("changed") or 0)
        )
        if sensitive:
            payload: dict = {
                "ok": ok,
                "changed": changed,
                "replaced_source": rep_src,
                "replaced_target": rep_tgt,
                "mode": "sensitive",
                "redacted": True,
            }
            if not ok and data.get("detail"):
                payload["detail"] = str(data["detail"])
        else:
            payload = {**data, "changed": changed}
        if args.json:
            _json_out(payload)
        else:
            if not ok and data.get("detail"):
                print(str(data["detail"]))
            elif changed == 0:
                print("专名词表无命中可替换的别名（未修改）")
            else:
                print(f"专名词表批量替换完成（变更 {changed} 处）")
        return payload

    if action == "extract":
        data = client.post("/api/glossary/extract", {})
        payload = {"count": len(data.get("entities") or data.get("entries") or []), "mode": "sensitive", "redacted": True} if sensitive else data
        if args.json:
            _json_out(payload)
        else:
            print(f"AI 术语提取完成：{len(data.get('entities') or data.get('entries') or [])} 项")
        return payload

    if action == "extract-prompt":
        data = client.post("/api/glossary/extract-prompt", {})
        out_arg = str(getattr(args, "out", "") or "").strip()
        out_file = ""
        if out_arg:
            p = Path(out_arg).expanduser().resolve()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(str(data.get("prompt") or ""), encoding="utf-8")
            out_file = str(p)
        payload = {"ok": True, "out_file": out_file, "mode": "sensitive", "redacted": True} if sensitive else {**data, **({"out_file": out_file} if out_file else {})}
        if args.json:
            _json_out(payload)
        else:
            print("已生成术语提取提示词" + (f" → {out_file}" if out_file else ""))
        return payload

    if action == "global":
        g_act = str(getattr(args, "glossary_global_action", "") or "").strip()
        if g_act == "list":
            data = client.get("/api/glossary/global")
            payload = {"count": len(data.get("entities") or data.get("entries") or []), "mode": "sensitive", "redacted": True} if sensitive else data
        elif g_act == "set":
            src_path = Path(args.file).expanduser()
            if not src_path.exists():
                raise CliError(f"全局词表 JSON 文件不存在：{src_path}")
            raw = json.loads(src_path.read_text(encoding="utf-8-sig"))
            entities = raw.get("entities") if isinstance(raw, dict) else raw
            data = client.post("/api/glossary/global", {"entities": entities or []})
            payload = {"count": len(data.get("entities") or []), "mode": "sensitive", "redacted": True} if sensitive else data
        elif g_act == "promote":
            data = client.post("/api/glossary/global/promote", {})
            payload = {"count": len(data.get("entities") or []), "mode": "sensitive", "redacted": True} if sensitive else data
        elif g_act == "match":
            data = client.post("/api/glossary/global/match", {})
            payload = {"matched": len(data.get("matched") or data.get("entities") or []), "mode": "sensitive", "redacted": True} if sensitive else data
        else:
            raise CliError(f"未知的 glossary global 子命令：{g_act}")
        if args.json:
            _json_out(payload)
        else:
            print(f"全局词表 {g_act} 完成")
        return payload

    raise CliError(f"未知的 glossary 子命令：{action}")

