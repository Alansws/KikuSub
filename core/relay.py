"""人工外带中转接力（Sensitive / 手动外部平台工作流）。

纯内核模块，零 FastAPI / UI 依赖：
- 导出：将当前字幕按章节或固定批大小（默认 150 句）切成若干可直接整文件复制进外部平台
  （如 AI Studio）的 ``batch-XX-input.txt``，同时生成空壳 ``batch-XX-output.txt``
  与带源指纹 ``digest`` 的 ``manifest.json``；
- 导入：读取用户填回的 ``batch-XX-output.txt``，先校验源指纹（不符则 409 零写入），
  再校验每批条数与序号（防止贴错批或漏条），彻底丢弃外部平台输出的时间码（时间轴 100%
  取自当前 ``cues``，守卫 D-1），组装为标准 KikuSub 提案。
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from . import ai_client
from . import ai_polish
from . import ai_proposal as proposals
from . import ai_translate
from . import glossary as glossary_store
from . import prompts as prompt_store
from . import proposal_srt
from .textio import write_text_atomic

RELAY_VERSION = 1
MANIFEST_FILENAME = "manifest.json"
README_FILENAME = "README.txt"
DEFAULT_BATCH_SIZE = 150
MIN_BATCH_SIZE = 1
MAX_BATCH_SIZE = 500

_FENCE_RE = re.compile(r"```[A-Za-z0-9_+.-]*[ \t]*\r?\n(.*?)```", re.DOTALL)
_SRT_INDEX_BLOCK_RE = re.compile(
    r"(?:^|\n)[ \t]*(\d+)[ \t]*\r?\n[ \t]*\d{1,2}:\d{2}:\d{2}[,.]\d{1,3}[ \t]*-->"
)


class RelayError(ValueError):
    """中转包导出或导入校验失败；``status`` 对应 HTTP 状态码（409 过期 / 422 缺批或错条）。"""

    def __init__(self, message: str, *, status: int = 422) -> None:
        super().__init__(message)
        self.status = int(status)


def _strip_fences(text: str) -> str:
    raw = (text or "").lstrip("\ufeff").strip()
    match = _FENCE_RE.search(raw)
    if match:
        return match.group(1).strip()
    return raw


def _clamp_batch_size(batch_size: int | None) -> int:
    try:
        value = int(DEFAULT_BATCH_SIZE if batch_size is None else batch_size)
    except (TypeError, ValueError):
        value = DEFAULT_BATCH_SIZE
    return max(MIN_BATCH_SIZE, min(MAX_BATCH_SIZE, value))


def _normalize_scope(
    total: int,
    range_from: int | None,
    range_to: int | None,
) -> tuple[int, int]:
    if total <= 0:
        raise RelayError("当前没有字幕，无法导出中转包", status=409)
    if range_from is None and range_to is None:
        return (1, total)
    first = max(1, int(range_from if range_from is not None else 1))
    last = min(total, int(range_to if range_to is not None else total))
    if first > last:
        raise RelayError(f"处理范围不合法：第 {first}–{last} 条（共 {total} 条）", status=422)
    return (first, last)


def _interval_chapters(chapters) -> list[tuple[float, float, str]]:
    out: list[tuple[float, float, str]] = []
    for ch in chapters or []:
        start = getattr(ch, "start", None) if not isinstance(ch, dict) else ch.get("start")
        end = getattr(ch, "end", None) if not isinstance(ch, dict) else ch.get("end")
        title = getattr(ch, "title", "") if not isinstance(ch, dict) else ch.get("title", "")
        if start is None or end is None:
            continue
        s0, s1 = float(start), float(end)
        if s1 > s0:
            out.append((s0, s1, str(title or "").strip()))
    out.sort(key=lambda item: (item[0], item[1]))
    return out


def plan_relay_batches(
    cues,
    *,
    first: int,
    last: int,
    batch_size: int = DEFAULT_BATCH_SIZE,
    by_chapters: bool = False,
    chapters=None,
) -> list[dict[str, Any]]:
    """切分中转批次；按章节切分时若单章超过 ``batch_size`` 会自动继续拆批。"""
    limit = _clamp_batch_size(batch_size)
    raw_groups: list[tuple[int, int, str]] = []

    intervals = _interval_chapters(chapters) if by_chapters else []
    if intervals:
        # 将 [first..last] 每条字幕按中点归入对应区间章节，保持连续不乱序
        current_label: str | None = None
        group_start = first
        for idx in range(first, last + 1):
            cue = cues[idx - 1]
            mid = 0.5 * (float(cue.start) + float(cue.end))
            matched = ""
            for ch_idx, (c0, c1, title) in enumerate(intervals, start=1):
                if c0 - 1e-6 <= mid <= c1 + 1e-6:
                    matched = title or f"第 {ch_idx} 章"
                    break
            label = matched or "未归章片段"
            if current_label is None:
                current_label = label
                group_start = idx
            elif label != current_label:
                raw_groups.append((group_start, idx - 1, current_label))
                current_label = label
                group_start = idx
        if current_label is not None:
            raw_groups.append((group_start, last, current_label))
    else:
        raw_groups.append((first, last, ""))

    batches: list[dict[str, Any]] = []
    batch_no = 0
    for g_start, g_end, g_label in raw_groups:
        sub_index = 0
        pos = g_start
        multi = (g_end - g_start + 1) > limit
        while pos <= g_end:
            sub_end = min(g_end, pos + limit - 1)
            batch_no += 1
            sub_index += 1
            if g_label:
                label = f"{g_label}（{sub_index}）" if multi else g_label
            else:
                label = f"第 {batch_no} 批"
            batches.append(
                {
                    "index": batch_no,
                    "label": label,
                    "from": pos,
                    "to": sub_end,
                    "count": sub_end - pos + 1,
                    "input_file": f"batch-{batch_no:02d}-input.txt",
                    "output_file": f"batch-{batch_no:02d}-output.txt",
                }
            )
            pos = sub_end + 1
    return batches


def _render_batch_prompt(
    cues,
    *,
    batch: dict[str, Any],
    kind: str,
    lang: str,
    mode: str,
    first: int,
    last: int,
    total: int,
    alt_cues=None,
    glossary_block: str = "",
    settings_path: Path | None = None,
) -> str:
    b_from = int(batch["from"])
    b_to = int(batch["to"])
    indices = list(range(b_from - 1, b_to))
    srt_a = ai_polish.srt_block(cues, indices)
    range_text = (
        f"本批第 {b_from}–{b_to} 条（共 {b_to - b_from + 1} 条，全片共 {total} 条）；"
        "必须严格保留每条序号与条数，逐条输出完整 SRT。"
    )
    if (first, last) != (1, total):
        range_text = (
            f"本次处理片段第 {first}–{last} 条，当前为其中第 {b_from}–{b_to} 条（共 {b_to - b_from + 1} 条）；"
            "必须严格保留每条序号与条数，逐条输出完整 SRT。"
        )

    if kind == "polish":
        srt_b = ""
        if mode == "dual" and alt_cues:
            t0 = cues[b_from - 1].start
            t1 = cues[b_to - 1].end
            b_indices = ai_polish.dual_context_cues(alt_cues, t0, t1)
            srt_b = ai_polish.srt_block(alt_cues, b_indices)
        category = (
            prompt_store.CATEGORY_POLISH_DUAL
            if mode == "dual"
            else prompt_store.CATEGORY_POLISH_SINGLE
        )
        prompt, template = prompt_store.render_prompt(
            srt_a,
            "",
            category=category,
            srt_a=srt_a,
            srt_b=srt_b,
            range_text=range_text,
            settings_path=settings_path,
        )
        if template is None:
            prompt = ai_polish.build_manual_prompt(
                srt_a, srt_b=srt_b, range_hint=range_text, dual=(mode == "dual")
            )
    else:
        prompt, template = prompt_store.render_prompt(
            srt_a,
            ai_translate.lang_name(lang),
            category=prompt_store.CATEGORY_TRANSLATE,
            range_text=range_text,
            settings_path=settings_path,
        )
        if template is None:
            prompt = ai_translate.build_manual_prompt(srt_a, lang)

    if glossary_block:
        prompt = prompt.rstrip() + "\n\n" + glossary_block
    return prompt.rstrip() + "\n"


def export_relay_bundle(
    out_dir: str | Path,
    cues,
    *,
    kind: str,
    lang: str = "",
    src_lang: str = "ja",
    mode: str = "single",
    alt_cues=None,
    glossary: list[dict] | None = None,
    chapters=None,
    by_chapters: bool = False,
    batch_size: int = DEFAULT_BATCH_SIZE,
    range_from: int | None = None,
    range_to: int | None = None,
    media_name: str = "",
    settings_path: Path | None = None,
) -> dict[str, Any]:
    """将字幕按批导出为本地人工外带中转包（返回仅含路径与计数的脱敏元数据，绝不含台词正文）。"""
    kind_clean = str(kind or "").strip().lower()
    if kind_clean not in ("polish", "translate"):
        raise RelayError(f"不支持的中转类型：{kind}（仅支持 polish / translate）", status=422)
    lang_clean = str(lang or "").strip()
    if kind_clean == "translate" and not lang_clean:
        raise RelayError("翻译中转包必须指定目标语种（如 zh-Hans）", status=422)
    mode_clean = str(mode or "single").strip().lower()
    if mode_clean not in ("single", "dual"):
        raise RelayError(f"不支持的润色模式：{mode}（仅支持 single / dual）", status=422)
    if kind_clean == "polish" and mode_clean == "dual" and not alt_cues:
        raise RelayError("双源润色中转包需要当前会话已有第二版字幕", status=409)

    total = len(cues)
    first, last = _normalize_scope(total, range_from, range_to)
    scoped = (first, last) != (1, total)
    scope_texts = [c.text for c in cues[first - 1 : last]]
    digest = proposals.source_digest(scope_texts)
    digest_b = (
        proposals.source_digest([c.text for c in alt_cues])
        if (kind_clean == "polish" and mode_clean == "dual" and alt_cues)
        else ""
    )

    batches = plan_relay_batches(
        cues,
        first=first,
        last=last,
        batch_size=batch_size,
        by_chapters=by_chapters,
        chapters=chapters,
    )

    target_dir = Path(out_dir).expanduser().resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    glossary_entries = list(glossary or [])
    # 按通道投影：翻译包只带「译名法条」，润色包只带「原文写法法条」。
    glossary_block = glossary_store.format_prompt_block(glossary_entries, kind=kind_clean)

    for batch in batches:
        prompt_text = _render_batch_prompt(
            cues,
            batch=batch,
            kind=kind_clean,
            lang=lang_clean,
            mode=mode_clean,
            first=first,
            last=last,
            total=total,
            alt_cues=alt_cues,
            glossary_block=glossary_block,
            settings_path=settings_path,
        )
        write_text_atomic(target_dir / batch["input_file"], prompt_text)
        output_path = target_dir / batch["output_file"]
        write_text_atomic(output_path, "")

    manifest = {
        "version": RELAY_VERSION,
        "kind": kind_clean,
        "lang": lang_clean,
        "src_lang": str(src_lang or "ja").strip() or "ja",
        "mode": mode_clean if kind_clean == "polish" else "single",
        "media_name": str(media_name or ""),
        "created_at": round(time.time(), 3),
        "source": {
            "count": len(scope_texts),
            "total": total,
            "digest": digest,
            "digest_b": digest_b,
            "range": {"from": first, "to": last, "count": len(scope_texts)} if scoped else None,
        },
        "glossary_count": len(glossary_entries),
        "batches": batches,
    }
    manifest_path = target_dir / MANIFEST_FILENAME
    write_text_atomic(manifest_path, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")

    readme_lines = [
        f"KikuSub 人工外带中转包（{kind_clean}{' · ' + lang_clean if lang_clean else ''}）",
        f"批次总数：{len(batches)}（共 {len(scope_texts)} 条字幕，范围第 {first}–{last} 条）",
        "",
        "操作步骤：",
        "1. 依次打开每个 batch-XX-input.txt，全选复制并粘贴到外部模型平台（如 AI Studio）。",
        "2. 将平台返回的完整 SRT（保持原条数与序号）粘贴保存到对应的 batch-XX-output.txt。",
        "3. 全部填回后回到终端执行：",
        f"   kikusub relay import --dir \"{target_dir}\" --apply",
    ]
    write_text_atomic(target_dir / README_FILENAME, "\n".join(readme_lines) + "\n")

    return {
        "dir": str(target_dir),
        "manifest_path": str(manifest_path),
        "kind": kind_clean,
        "lang": lang_clean,
        "mode": manifest["mode"],
        "digest": digest,
        "total_cues": total,
        "scope_count": len(scope_texts),
        "range": {"from": first, "to": last},
        "glossary_count": len(glossary_entries),
        "batch_count": len(batches),
        "batches": batches,
    }


def _check_srt_sequence_numbers(
    raw_text: str,
    *,
    b_from: int,
    b_to: int,
    batch_index: int,
) -> None:
    """校验 SRT 块序号必须是本批全局序号 [b_from..b_to] 或局部序号 [1..count]，防止贴错批次。"""
    nums = [int(m.group(1)) for m in _SRT_INDEX_BLOCK_RE.finditer(raw_text)]
    expected_count = b_to - b_from + 1
    if len(nums) != expected_count:
        return  # 条数不符交由 align_model_srt 统一给出清晰错误
    global_seq = list(range(b_from, b_to + 1))
    local_seq = list(range(1, expected_count + 1))
    if nums != global_seq and nums != local_seq:
        raise RelayError(
            f"第 {batch_index} 批（期望第 {b_from}–{b_to} 条）序号不匹配："
            f"实际起止为 #{nums[0]}–#{nums[-1]}，请确认没有把别的批次结果粘贴进本文件",
            status=422,
        )


def _parse_batch_output(
    raw_text: str,
    slice_cues,
    *,
    batch: dict[str, Any],
    kind: str,
) -> tuple[dict[int, str], list[str]]:
    cleaned = _strip_fences(raw_text)
    b_idx = int(batch["index"])
    b_from = int(batch["from"])
    b_to = int(batch["to"])
    expected = b_to - b_from + 1
    if not cleaned:
        raise RelayError(
            f"第 {b_idx} 批输出文件为空（{batch['output_file']}），请先把外部平台的结果填回后再导入",
            status=422,
        )

    # 兼容 JSON 形式 {"items": [{"i": N, "text": "..."}]}
    if cleaned.startswith("{"):
        try:
            data = json.loads(cleaned)
        except ValueError as exc:
            raise RelayError(f"第 {b_idx} 批 JSON 格式不合法：{exc}", status=422) from exc
        raw_items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(raw_items, list):
            raise RelayError(f"第 {b_idx} 批 JSON 缺少 items 数组", status=422)
        got: dict[int, str] = {}
        for row in raw_items:
            if not isinstance(row, dict):
                continue
            idx = row.get("i")
            text = row.get("text")
            if isinstance(idx, int) and not isinstance(idx, bool) and isinstance(text, str):
                got[idx] = text.strip()
        expected_ids = list(range(b_from, b_to + 1))
        if sorted(got) != expected_ids:
            missing = [i for i in expected_ids if i not in got]
            extra = [i for i in got if i not in expected_ids]
            raise RelayError(
                f"第 {b_idx} 批 JSON 序号与本批第 {b_from}–{b_to} 条不符"
                f"（缺 {len(missing)} 条，多 {len(extra)} 条）",
                status=422,
            )
        return got, []

    _check_srt_sequence_numbers(cleaned, b_from=b_from, b_to=b_to, batch_index=b_idx)
    scope_label = f"第 {b_idx} 批（期望第 {b_from}–{b_to} 条，共 {expected} 条）"
    try:
        pairs, warnings = proposal_srt.align_model_srt(
            cleaned,
            slice_cues,
            reject_hint="漏改" if kind == "polish" else "漏翻",
            scope_label=scope_label,
        )
    except ai_client.AiError as exc:
        raise RelayError(str(exc), status=422) from exc

    overrides = {b_from + offset: after for offset, (_before, after) in enumerate(pairs)}
    prefixed_warnings = [f"第 {b_idx} 批：{w}" for w in warnings]
    return overrides, prefixed_warnings


def import_relay_bundle(
    relay_dir: str | Path,
    cues,
    *,
    alt_cues=None,
) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
    """读取并校验人工填回的中转包，返回 ``(标准提案 dict, 警告列表, 汇总元数据)``。

    - 源指纹 ``digest``（及双源 ``digest_b``）不符 → 抛出 ``RelayError(status=409)``；
    - 缺文件、空文件、条数/序号不符 → 抛出 ``RelayError(status=422)``；
    - 全部时间轴取自当前 ``cues``，彻底免疫外部平台篡改时间码（D-1）。
    """
    target_dir = Path(relay_dir).expanduser().resolve()
    manifest_path = target_dir / MANIFEST_FILENAME
    if not manifest_path.exists():
        raise RelayError(f"中转目录缺少清单文件：{manifest_path}", status=422)
    try:
        manifest = json.loads(manifest_path.read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise RelayError(f"无法读取中转清单 {MANIFEST_FILENAME}：{exc}", status=422) from exc
    if not isinstance(manifest, dict) or manifest.get("version") != RELAY_VERSION:
        raise RelayError("中转清单版本不受支持或格式损坏", status=422)

    kind = str(manifest.get("kind") or "").strip().lower()
    if kind not in ("polish", "translate"):
        raise RelayError(f"中转清单里的类型不合法：{kind}", status=422)
    lang = str(manifest.get("lang") or "").strip()
    src_lang = str(manifest.get("src_lang") or "ja").strip() or "ja"
    if kind == "translate" and not lang:
        raise RelayError("翻译中转清单缺少目标语种 lang", status=422)

    source = manifest.get("source")
    if not isinstance(source, dict):
        raise RelayError("中转清单缺少 source 源指纹信息", status=422)
    expected_digest = str(source.get("digest") or "").strip()
    expected_digest_b = str(source.get("digest_b") or "").strip()
    expected_count = int(source.get("count") or 0)
    raw_range = source.get("range")

    total = len(cues)
    if total <= 0:
        raise RelayError("当前会话没有字幕，无法导入中转包", status=409)

    if isinstance(raw_range, dict):
        first = int(raw_range.get("from") or 1)
        last = int(raw_range.get("to") or total)
    else:
        first, last = 1, total

    if first < 1 or last > total or (last - first + 1) != expected_count:
        raise RelayError(
            f"当前字幕条数已变化（中转包导出时范围第 {first}–{last} 条共 {expected_count} 条，当前总计 {total} 条），"
            "请重新导出中转包",
            status=409,
        )

    scope_texts = [c.text for c in cues[first - 1 : last]]
    current_digest = proposals.source_digest(scope_texts)
    if not expected_digest or current_digest != expected_digest:
        raise RelayError(
            "字幕在导出中转包之后已被修改（源指纹 digest 不匹配），已拒绝导入；请重新导出中转包",
            status=409,
        )

    texts_b: list[str] | None = None
    if expected_digest_b:
        if not alt_cues:
            raise RelayError("中转包绑定了第二版字幕，但当前会话没有第二版（digest_b 不匹配）", status=409)
        texts_b = [c.text for c in alt_cues]
        if proposals.source_digest(texts_b) != expected_digest_b:
            raise RelayError("第二版字幕在导出中转包后已变化（digest_b 不匹配）", status=409)

    batches = manifest.get("batches")
    if not isinstance(batches, list) or not batches:
        raise RelayError("中转清单缺少批次列表 batches", status=422)

    overrides: dict[int, str] = {}
    warnings: list[str] = []
    covered: set[int] = set()
    for batch in batches:
        if not isinstance(batch, dict):
            raise RelayError("中转清单批次项格式无效", status=422)
        b_from = int(batch.get("from") or 0)
        b_to = int(batch.get("to") or 0)
        out_name = str(batch.get("output_file") or "").strip()
        if not out_name or b_from < first or b_to > last or b_from > b_to:
            raise RelayError("中转清单批次范围或文件名无效", status=422)
        if (
            "/" in out_name
            or "\\" in out_name
            or out_name in {".", ".."}
            or Path(out_name).is_absolute()
        ):
            raise RelayError("中转清单批次文件名不合法", status=422)
        out_path = (target_dir / out_name).resolve()
        if not out_path.is_relative_to(target_dir):
            raise RelayError("中转清单批次文件路径越界", status=422)
        if not out_path.exists():
            raise RelayError(f"缺少第 {batch.get('index')} 批输出文件：{out_name}", status=422)
        try:
            raw_output = out_path.read_text("utf-8")
        except OSError as exc:
            raise RelayError(f"无法读取 {out_name}：{exc}", status=422) from exc

        slice_cues = list(cues[b_from - 1 : b_to])
        batch_overrides, batch_warnings = _parse_batch_output(
            raw_output,
            slice_cues,
            batch=batch,
            kind=kind,
        )
        overrides.update(batch_overrides)
        covered.update(batch_overrides.keys())
        warnings.extend(batch_warnings)

    expected_all = set(range(first, last + 1))
    if covered != expected_all:
        missing = sorted(expected_all - covered)
        raise RelayError(
            f"中转包覆盖不完整，缺少 {len(missing)} 条（如 #{missing[0]}）", status=422
        )

    scoped = (first, last) != (1, total)
    items = [
        {
            "i": first + offset,
            "before": before,
            "after": overrides[first + offset],
            "note": "",
        }
        for offset, before in enumerate(scope_texts)
    ]
    proposal = proposals.build_proposal(
        kind=kind,
        src_lang=src_lang,
        dst_lang=lang if kind == "translate" else "",
        texts=scope_texts,
        texts_b=texts_b,
        items=items,
        model="manual-relay",
        entry="relay",
        chunks=len(batches),
        cue_span=(first, last) if scoped else None,
    )
    check = proposals.validate_proposal(
        proposal,
        scope_texts,
        texts_b,
        span=(first, last) if scoped else None,
    )
    if not check.ok:
        raise RelayError("；".join(check.errors[:3]) or "中转提案校验失败", status=check.status)

    changed = sum(
        1 for item in items if (item["after"] != item["before"] if kind == "polish" else bool(item["after"].strip()))
    )
    meta = {
        "dir": str(target_dir),
        "kind": kind,
        "lang": lang,
        "batch_count": len(batches),
        "total_items": len(items),
        "changed": changed,
        "range": {"from": first, "to": last},
        "digest": current_digest,
    }
    return proposal, warnings + check.warnings, meta
