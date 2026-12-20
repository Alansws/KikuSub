"""`kikusub listen` 与 `kikusub rescue`（4 候选分声道急救 + 敏感模式零正文脱敏）。

从 `tools/kikusub/kikusub.py` 拆出独立模块，严守大文件行数预算红线（`kikusub.py <= 5788`），
且不反向 import `kikusub`（通过参数接收轻量回调），避免 `__main__` 与 PyInstaller 打包态双导入。
"""

from __future__ import annotations

import difflib
import math
import re
from pathlib import Path
from typing import Any, Callable

_RESCUE_TOKEN_RE = re.compile(r"^[0-9a-f]{16}$")
_BAD_FLAGS = {"empty", "weak", "noisy_sfx", "repetitive"}
_NORM_PUNCT_RE = re.compile(r"[\s\u3000、。，．,.!！?？…‥・:：;；「」『』（）()【】〔〕\"'`\-—―ー〜～♪♫]+")


def _text_similarity(a: str, b: str) -> float:
    na = _NORM_PUNCT_RE.sub("", str(a or ""))
    nb = _NORM_PUNCT_RE.sub("", str(b or ""))
    if not na or not nb:
        return 1.0
    return difflib.SequenceMatcher(None, na, nb).ratio()


def _max_channel_dbfs(channel_stats: dict[str, Any]) -> float | None:
    vals: list[float] = []
    for key in ("L_dbfs", "R_dbfs"):
        raw = channel_stats.get(key)
        if raw is None or isinstance(raw, bool):
            continue
        try:
            num = float(raw)
        except (TypeError, ValueError):
            continue
        if math.isfinite(num):
            vals.append(num)
    return max(vals) if vals else None


def _cand_flag(cand: dict[str, Any]) -> str:
    quality = cand.get("quality") if isinstance(cand.get("quality"), dict) else {}
    return str(quality.get("flag") or "")


def _pick_best_ear_track(
    out_candidates: list[dict[str, Any]],
    channel_stats: dict[str, Any],
) -> str:
    by_id = {str(c.get("id") or ""): c for c in out_candidates if c.get("id")}
    eff = str(channel_stats.get("effective_dominant") or "")
    if eff in ("L", "R") and eff in by_id:
        return eff
    dom = str(channel_stats.get("dominant") or "")
    if dom in ("L", "R") and dom in by_id:
        return dom
    non_empty_lr = [
        track
        for track in ("L", "R")
        if track in by_id
        and _cand_flag(by_id[track]) != "empty"
        and int(by_id[track].get("char_count") or 0) > 0
    ]
    if len(non_empty_lr) == 1:
        return non_empty_lr[0]
    for fallback in ("M_lvl", "M"):
        if fallback in by_id:
            return fallback
    return str(out_candidates[0].get("id") or "") if out_candidates else ""


def _parse_export_tracks(raw: str) -> list[str]:
    """解析 `--export-track` 参数为大小写不敏感保序去重后的轨道列表。"""
    seen: set[str] = set()
    tracks: list[str] = []
    for part in str(raw or "").split(","):
        item = part.strip()
        if not item:
            continue
        key = item.lower()
        if key in seen:
            continue
        seen.add(key)
        tracks.append(item)
    return tracks


def _derive_track_out_path(out_arg: str, track_id: str, multi: bool) -> str:
    if not multi or not out_arg:
        return out_arg
    p = Path(out_arg)
    return str(p.with_name(f"{p.stem}_{track_id}{p.suffix or '.wav'}"))


def _ear_export_spec(
    out_candidates: list[dict[str, Any]],
    channel_stats: dict[str, Any],
) -> str:
    by_id = {str(c.get("id") or ""): c for c in out_candidates if c.get("id")}
    if "L" in by_id and "R" in by_id:
        return "L,R"
    return _pick_best_ear_track(out_candidates, channel_stats)


def _is_sparse_adopt(
    cand: dict[str, Any],
    window_dur: float | None,
    *,
    sensitive: bool,
) -> bool:
    if window_dur is None or window_dur < 2.5:
        return False
    quality = cand.get("quality") if isinstance(cand.get("quality"), dict) else {}
    raw_eff = quality.get("effective_char_count")
    if isinstance(raw_eff, int) and not isinstance(raw_eff, bool):
        effective_chars = raw_eff
    elif not sensitive and "text" in cand:
        effective_chars = len(_NORM_PUNCT_RE.sub("", str(cand.get("text") or "")))
    else:
        effective_chars = int(cand.get("char_count") or 0)
    return effective_chars <= 4


def _build_export_hint(job_id: str, ear_spec: str) -> str:
    return (
        f"kikusub rescue --from-job {job_id} --export-track {ear_spec}"
        " --out <GEMINI_WORKSPACE_DIR>/clip.wav --json"
    )


def _recommend_rescue_action(
    out_candidates: list[dict[str, Any]],
    channel_stats: dict[str, Any],
    *,
    sensitive: bool,
    job_id: str,
    adopted_id: str = "",
    exported_track: str = "",
    window_dur: float | None = None,
) -> dict[str, str]:
    if adopted_id:
        return {
            "next_action": "adopted",
            "recommended_track": adopted_id,
            "decision_reason": f"已采纳候选轨 {adopted_id}",
        }
    if exported_track:
        if "," in exported_track:
            reason = (
                "已导出双耳独立候选音频，请并行使用支持音频的工具试听"
                " exports[].exported_path 后再决定 edit/insert 或 handoff"
            )
        else:
            reason = (
                "已导出候选音频，请使用支持音频的工具试听 export.exported_path"
                " 后再决定 edit/insert 或 handoff"
            )
        return {
            "next_action": "listen_exported",
            "recommended_track": exported_track,
            "decision_reason": reason,
        }
    if not out_candidates:
        return {
            "next_action": "review",
            "recommended_track": "",
            "decision_reason": "无可用候选轨，请复核时间窗",
        }

    by_id = {str(c.get("id") or ""): c for c in out_candidates if c.get("id")}
    ear_spec = _ear_export_spec(out_candidates, channel_stats)

    def _sparse_review(track_id: str) -> dict[str, str]:
        res_sparse: dict[str, str] = {
            "next_action": "review",
            "recommended_track": track_id,
            "decision_reason": (
                "急救窗口较长但候选有效字数极少，疑似截断残片，"
                "请结合上下文复核或按 export_hint 试听原声"
            ),
        }
        if not sensitive and job_id and ear_spec:
            res_sparse["export_hint"] = _build_export_hint(job_id, ear_spec)
        return res_sparse

    if "L" in by_id and "R" in by_id:
        l_flag = _cand_flag(by_id["L"])
        r_flag = _cand_flag(by_id["R"])
        if l_flag == "clean" and r_flag in _BAD_FLAGS:
            if _is_sparse_adopt(by_id["L"], window_dur, sensitive=sensitive):
                return _sparse_review("L")
            return {
                "next_action": "adopt",
                "recommended_track": "L",
                "decision_reason": "唯一干净单声道，优先于混音轨采纳",
            }
        if r_flag == "clean" and l_flag in _BAD_FLAGS:
            if _is_sparse_adopt(by_id["R"], window_dur, sensitive=sensitive):
                return _sparse_review("R")
            return {
                "next_action": "adopt",
                "recommended_track": "R",
                "decision_reason": "唯一干净单声道，优先于混音轨采纳",
            }
        if l_flag == "clean" and r_flag == "clean":
            eff = str(channel_stats.get("effective_dominant") or "")
            dom = str(channel_stats.get("dominant") or "")
            rec = eff if eff in ("L", "R") else (dom if dom in ("L", "R") else "")
            l_text = str(by_id["L"].get("text") or "")
            r_text = str(by_id["R"].get("text") or "")
            if not sensitive and _text_similarity(l_text, r_text) < 0.45:
                ear_label = "导出双耳独立原声" if ear_spec == "L,R" else "导出主导轨原声"
                result_div: dict[str, str] = {
                    "next_action": "review",
                    "recommended_track": rec,
                    "decision_reason": f"双耳均清晰但文本分歧较大，建议结合上下文择优或按 export_hint {ear_label}试听确认",
                }
                if job_id and ear_spec:
                    result_div["export_hint"] = _build_export_hint(job_id, ear_spec)
                return result_div
            return {
                "next_action": "review",
                "recommended_track": rec,
                "decision_reason": "双耳均清晰，请结合上下文或 B 轨择优采纳",
            }

    for mix_track in ("M_lvl", "M"):
        if mix_track in by_id and _cand_flag(by_id[mix_track]) == "clean":
            if _is_sparse_adopt(by_id[mix_track], window_dur, sensitive=sensitive):
                return _sparse_review(mix_track)
            return {
                "next_action": "adopt",
                "recommended_track": mix_track,
                "decision_reason": f"混音轨 {mix_track} 清晰可采纳",
            }

    all_empty = all(
        _cand_flag(c) == "empty" and int(c.get("char_count") or 0) == 0
        for c in out_candidates
    )
    max_db = _max_channel_dbfs(channel_stats)
    if all_empty and max_db is not None and max_db < -45.0:
        return {
            "next_action": "skip_empty",
            "recommended_track": "",
            "decision_reason": "全轨为空且电平极低（<-45 dBFS），大概率无台词",
        }

    best_track = _pick_best_ear_track(out_candidates, channel_stats)
    if not sensitive:
        ear_label = "导出双耳独立原声" if ear_spec == "L,R" else "导出最佳单轨"
        result: dict[str, str] = {
            "next_action": "tier3_ear",
            "recommended_track": best_track,
            "decision_reason": f"本地急救各轨未达 clean，建议{ear_label}进行多模态原生试听",
        }
        if ear_spec and job_id:
            result["export_hint"] = _build_export_hint(job_id, ear_spec)
        return result
    return {
        "next_action": "review",
        "recommended_track": best_track,
        "decision_reason": "敏感模式禁止导出音频，请复核或登记 handoff",
    }


def run_listen(
    client: Any,
    args: Any,
    *,
    cli_error: type[Exception],
    default_engine: Callable[[Any], str],
    poll_job: Callable[..., dict],
    redact_text_meta: Callable[[str | None], int],
    tc: Callable[[float], str],
    json_out: Callable[[Any], None],
) -> dict:
    snapshot = client.get("/api/cues")
    cues = snapshot.get("cues") or []
    index = int(args.index)
    if index < 1 or index > len(cues):
        raise cli_error(f"第 {index} 句不存在（共 {len(cues)} 条）")
    cue = cues[index - 1]
    engine = args.engine or default_engine(client)
    body = {
        "media_id": (client.get("/api/session").get("media") or {}).get("id") or "",
        "kind": "compare",
        "engine": engine,
        "separate_vocals": bool(args.separate),
        "ranges": [
            {
                "index": index - 1,
                "start": float(cue["start"]),
                "end": float(cue["end"]),
                "prev_end": float(cues[index - 2]["end"]) if index > 1 else None,
                "next_start": float(cues[index]["start"]) if index < len(cues) else None,
            }
        ],
    }
    if not body["media_id"]:
        raise cli_error("当前会话没有绑定媒体")
    job = client.post("/api/jobs", body, actor_label=f"重听第 {index} 条")
    job_id = str(job.get("id") or "")
    if not job_id:
        raise cli_error("服务端没有返回任务 id")
    state = poll_job(
        client,
        job_id,
        timeout=float(args.timeout),
        quiet=bool(args.json),
        action_name="重听",
    )
    result = state.get("result") or {}
    text = ""
    for item in result.get("texts") or []:
        if int(item.get("index", -1)) == index - 1:
            text = str(item.get("text") or "")
            break
    sensitive = client.is_sensitive()
    if sensitive:
        payload = {
            "mode": "sensitive",
            "redacted": True,
            "cue": {
                "i": index,
                "start": cue["start"],
                "end": cue["end"],
                "char_count": redact_text_meta(cue.get("text")),
            },
            "listen": {
                "engine": result.get("engine") or engine,
                "engine_name": result.get("engine_name") or engine,
                "separate": bool(result.get("separate")),
                "char_count": redact_text_meta(text),
                "changed": str(cue.get("text") or "").strip() != text.strip(),
                "elapsed": result.get("elapsed"),
            },
        }
    else:
        payload = {
            "cue": {
                "i": index,
                "start": cue["start"],
                "end": cue["end"],
                "text": cue.get("text"),
            },
            "listen": {
                "engine": result.get("engine") or engine,
                "engine_name": result.get("engine_name") or engine,
                "separate": bool(result.get("separate")),
                "text": text,
                "elapsed": result.get("elapsed"),
            },
        }
    if args.json:
        json_out(payload)
        return payload
    print(
        f"第 {index} 句  {tc(cue['start'])} → {tc(cue['end'])}"
        + ("  ·  [敏感脱敏]" if sensitive else "")
    )
    mode = "分离人声" if payload["listen"]["separate"] else "原声"
    if sensitive:
        print(f"当前    [已脱敏 · {payload['cue']['char_count']}字]")
        print(
            f"重听    [{payload['listen']['engine_name']} · {mode}] "
            f"[已脱敏 · {payload['listen']['char_count']}字 · "
            f"{'有变化' if payload['listen']['changed'] else '一致'}]"
        )
    else:
        print(f"当前    {cue.get('text') or '—'}")
        print(f"重听    [{payload['listen']['engine_name']} · {mode}] {text or '—'}")
    return payload


def _match_candidate(candidates: list[dict], target_id: str) -> dict | None:
    needle = target_id.strip().lower()
    if not needle:
        return None
    for cand in candidates:
        cid = str(cand.get("id") or "").strip().lower()
        if cid == needle:
            return cand
    return None


def _extract_audio_token(audio_url: str) -> str:
    """从 `/media/rescue/<16hex>.wav?token=...` 提取 16 位 hex 令牌。"""
    clean = str(audio_url or "").split("?", 1)[0].strip()
    if not clean:
        return ""
    name = clean.rsplit("/", 1)[-1].lower()
    if name.endswith(".wav"):
        name = name[:-4]
    return name if _RESCUE_TOKEN_RE.match(name) else ""


def _resolve_export_path(out_arg: str) -> str:
    raw = str(out_arg or "").strip()
    if not raw:
        return ""
    return str(Path(raw).expanduser().resolve())


def _export_rescue_token(
    client: Any,
    token: str,
    out_arg: str,
    *,
    cli_error: type[Exception],
) -> dict[str, Any]:
    if client.is_sensitive():
        raise cli_error("敏感隔离模式（sensitive）禁止导出候选音频片段")
    tok = str(token or "").strip().lower()
    if tok.endswith(".wav"):
        tok = tok[:-4]
    if not _RESCUE_TOKEN_RE.match(tok):
        raise cli_error(f"无效的候选音频 token（需 16 位十六进制）：{token!r}")
    body: dict[str, Any] = {"token": tok}
    resolved = _resolve_export_path(out_arg)
    if resolved:
        body["path"] = resolved
    res = client.post("/api/rescue/export", body, actor_label="导出急救候选音频")
    return {
        "ok": True,
        "exported_path": str(res.get("path") or ""),
        "filename": str(res.get("filename") or ""),
        "exported_size": int(res.get("size") or 0),
        "token": str(res.get("token") or tok),
    }


def _clean_adopt_cues(cand: dict) -> list[dict]:
    out: list[dict] = []
    for raw in cand.get("cues") or []:
        text = str(raw.get("text") or "").strip()
        if not text:
            continue
        try:
            start = float(raw["start"])
            end = float(raw["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if end <= start:
            continue
        out.append({"start": start, "end": end, "text": text})
    return out


def run_rescue(
    client: Any,
    args: Any,
    *,
    cli_error: type[Exception],
    current_engine_key: Callable[[dict], str],
    poll_job: Callable[..., dict],
    redact_text_meta: Callable[[str | None], int],
    tc: Callable[[float], str],
    range_with_tc: Callable[[float, float], dict],
    json_out: Callable[[Any], None],
) -> dict:
    """分声道 4 候选急救（L / R / M_lvl / M），可选 `--adopt <ID>` 原子写回。

    - 只读模式走 `POST /api/jobs`（`apply="dry_run", audio_rescue=True`），绝不改写会话；
    - 传 `--from-job <job_id>` 时直接读取既有任务结果，零重跑即可 `--adopt` 或 `--export-track`；
    - 传 `--token <16hex>` 时在 Standard 模式下直接导出已落盘的候选 WAV；
    - 传 `--adopt <ID>` 时校验对应候选轨非空，随后复用 `/api/cues/apply-range`
      一步写入 50 步统一历史（`⌘Z` / `kikusub undo` 可撤）；
    - `sensitive` 模式下强制 `redacted: true`，stdout 剥离所有 `text` / `cues[].text` /
      `baseline.text` / `audio_url` / `audio_token`，仅输出 `id / label / cue_count / char_count / quality`；
      `--adopt` 仍可直接在本地回环内把服务端选定轨原子写回会话。
    """
    token_req = str(getattr(args, "token", "") or "").strip()
    from_job = str(getattr(args, "from_job", "") or "").strip()
    export_track = str(getattr(args, "export_track", "") or "").strip()
    out_arg = str(getattr(args, "out", "") or "").strip()
    adopt_req = str(getattr(args, "adopt", "") or "").strip()
    engine_arg = str(getattr(args, "engine", "") or "").strip()
    start_arg = getattr(args, "start", None)
    end_arg = getattr(args, "end", None)

    if token_req:
        if from_job or start_arg is not None or end_arg is not None or adopt_req or export_track:
            raise cli_error(
                "--token 不能与 --from-job / --from / --to / --adopt / --export-track 同时使用"
            )
    elif from_job:
        if start_arg is not None or end_arg is not None or engine_arg:
            raise cli_error("--from-job 不能与 --from / --to / --engine 同时使用")
    else:
        if start_arg is None or end_arg is None:
            raise cli_error("必须同时提供 --from 和 --to（或使用 --from-job / --token）")
        s0 = float(start_arg)
        s1 = float(end_arg)
        if s0 < 0:
            raise cli_error(f"起始时间不能为负：{s0}")
        if s1 <= s0:
            raise cli_error(f"时间窗不合法：--to ({s1}) 必须大于 --from ({s0})")

    if out_arg and not (token_req or export_track):
        raise cli_error("--out 必须配合 --token 或 --export-track 使用")

    if token_req:
        export_payload = _export_rescue_token(client, token_req, out_arg, cli_error=cli_error)
        if args.json:
            json_out(export_payload)
        else:
            print(
                f"已导出候选音频  {export_payload['exported_path']}"
                f" ({export_payload['exported_size']} B)"
            )
        return export_payload

    if from_job:
        state = client.get(f"/api/jobs/{from_job}")
        job_status = str(state.get("status") or "")
        if job_status != "done":
            err = str(state.get("error") or "").strip()
            detail = f"（{err}）" if err else ""
            raise cli_error(f"急救任务 {from_job} 状态为 {job_status or 'unknown'}，无法复用{detail}")
        result = state.get("result") or {}
        trimmed = result.get("trimmed") or []
        if "rescue" in trimmed:
            raise cli_error(
                "该急救任务结果已因超过最近 4 条保留上限被裁剪，请重新执行 kikusub rescue，"
                "或使用 --token <16hex> 直接导出音频"
            )
        rescue = result.get("rescue")
        if not isinstance(rescue, dict):
            raise cli_error("任务完成但服务端未返回 rescue 候选结果")
        rng_raw = rescue.get("range") or result.get("range") or {}
        raw_s0 = rng_raw.get("start") if isinstance(rng_raw, dict) else None
        raw_s1 = rng_raw.get("end") if isinstance(rng_raw, dict) else None
        if raw_s0 is None or raw_s1 is None:
            raise cli_error("急救任务结果缺少有效时间范围（range.start / range.end）")
        s0 = float(raw_s0)
        s1 = float(raw_s1)
        if s0 < 0 or s1 <= s0:
            raise cli_error(f"急救任务时间范围不合法：{s0} → {s1}")
        engine = str(result.get("engine") or "whisper")
        job_id = from_job
    else:
        session = client.get("/api/session")
        media_id = (session.get("media") or {}).get("id") or session.get("media_id") or ""
        if not media_id:
            raise cli_error("当前会话没有绑定媒体")

        engine = engine_arg or current_engine_key(session)
        body = {
            "media_id": media_id,
            "kind": "transcribe",
            "engine": engine,
            "start": s0,
            "end": s1,
            "keep_absolute_timeline": True,
            "apply": "dry_run",
            "audio_rescue": True,
            "write_audit": False,
            "persist_files": False,
            "params": {},
        }
        job = client.post("/api/jobs", body, actor_label=f"声道急救 {tc(s0)}–{tc(s1)}")
        job_id = str(job.get("id") or "")
        if not job_id:
            raise cli_error("服务端没有返回任务 id")
        state = poll_job(
            client,
            job_id,
            timeout=float(args.timeout),
            quiet=bool(args.json),
            action_name="声道急救",
        )

        result = state.get("result") or {}
        rescue = result.get("rescue")
        if not isinstance(rescue, dict):
            raise cli_error("任务完成但服务端未返回 rescue 候选结果")

    raw_candidates = [c for c in (rescue.get("candidates") or []) if isinstance(c, dict)]
    adopt_info: dict[str, Any] = {}
    if adopt_req:
        chosen = _match_candidate(raw_candidates, adopt_req)
        if chosen is None:
            avail = ", ".join(str(c.get("id") or "") for c in raw_candidates) or "无"
            raise cli_error(f"候选轨 {adopt_req!r} 不存在，可用候选：{avail}")
        chosen_id = str(chosen.get("id") or adopt_req)
        adopt_cues = _clean_adopt_cues(chosen)
        if not adopt_cues:
            raise cli_error(f"候选轨 {chosen_id} 没有可采纳的有效字幕文本，未写入")
        adopt_start = min(c["start"] for c in adopt_cues)
        adopt_end = max(c["end"] for c in adopt_cues)
        label = (
            str(getattr(args, "label", "") or "").strip()[:120]
            or f"音频急救：采纳 {chosen_id} ({engine})"
        )
        res = client.post(
            "/api/cues/apply-range",
            {
                "start": adopt_start,
                "end": adopt_end,
                "cues": adopt_cues,
                "label": label,
            },
            actor_label=f"声道急救采纳 {chosen_id}",
        )
        res_cues = res.get("cues")
        session_cue_count = (
            len(res_cues) if isinstance(res_cues, list) else res.get("cue_count")
        )
        adopt_info = {
            "adopted": chosen_id,
            "inserted": int(res.get("inserted", len(adopt_cues))),
            "removed": int(res.get("removed", 0)),
            "target_index": res.get("target_index"),
            "session_cue_count": session_cue_count,
            "checkpoint_label": str(res.get("label") or label),
            "qa_synced": bool(res.get("qa_synced")),
        }

    exports_list: list[dict[str, Any]] = []
    if export_track:
        if client.is_sensitive():
            raise cli_error("敏感隔离模式（sensitive）禁止导出候选音频片段")
        tracks = _parse_export_tracks(export_track)
        if not tracks:
            raise cli_error("无效的 --export-track 参数")
        avail = ", ".join(str(c.get("id") or "") for c in raw_candidates) or "无"
        resolved_tracks: list[tuple[str, str]] = []
        for req_track in tracks:
            chosen_export = _match_candidate(raw_candidates, req_track)
            if chosen_export is None:
                raise cli_error(f"候选轨 {req_track!r} 不存在，可用候选：{avail}")
            matched_id = str(chosen_export.get("id") or req_track)
            tok = _extract_audio_token(str(chosen_export.get("audio_url") or ""))
            if not tok:
                raise cli_error(f"候选轨 {matched_id!r} 缺少可导出的 audio_token")
            resolved_tracks.append((matched_id, tok))
        multi = len(resolved_tracks) > 1
        for matched_id, tok in resolved_tracks:
            target_out = _derive_track_out_path(out_arg, matched_id, multi)
            info = _export_rescue_token(client, tok, target_out, cli_error=cli_error)
            exports_list.append({**info, "track": matched_id})

    sensitive = client.is_sensitive()
    out_candidates: list[dict[str, Any]] = []
    for cand in raw_candidates:
        raw_cues = [c for c in (cand.get("cues") or []) if isinstance(c, dict)]
        raw_text = str(cand.get("text") or "")
        char_count = (
            redact_text_meta(raw_text)
            if raw_text
            else sum(redact_text_meta(c.get("text")) for c in raw_cues)
        )
        quality = dict(cand["quality"]) if isinstance(cand.get("quality"), dict) else {}
        raw_basis = raw_text if raw_text else "\n".join(str(c.get("text") or "") for c in raw_cues)
        quality.setdefault("effective_char_count", len(_NORM_PUNCT_RE.sub("", raw_basis)))
        if sensitive:
            out_candidates.append(
                {
                    "id": str(cand.get("id") or ""),
                    "label": str(cand.get("label") or ""),
                    "recipe": str(cand.get("recipe") or ""),
                    "cue_count": len(raw_cues),
                    "char_count": char_count,
                    "quality": quality,
                }
            )
        else:
            out_candidates.append(
                {
                    "id": str(cand.get("id") or ""),
                    "label": str(cand.get("label") or ""),
                    "recipe": str(cand.get("recipe") or ""),
                    "text": raw_text,
                    "cue_count": len(raw_cues),
                    "char_count": char_count,
                    "quality": quality,
                    "cues": [
                        {
                            "start": c.get("start"),
                            "end": c.get("end"),
                            "start_tc": tc(c.get("start") or 0.0),
                            "end_tc": tc(c.get("end") or 0.0),
                            "text": str(c.get("text") or ""),
                        }
                        for c in raw_cues
                    ],
                    "audio_url": str(cand.get("audio_url") or ""),
                    "audio_token": _extract_audio_token(str(cand.get("audio_url") or "")),
                }
            )

    baseline = rescue.get("baseline") if isinstance(rescue.get("baseline"), dict) else {}
    base_text = str(baseline.get("text") or "")
    if sensitive:
        out_baseline: dict[str, Any] = {"char_count": redact_text_meta(base_text)}
    else:
        out_baseline = {
            "text": base_text,
            "char_count": redact_text_meta(base_text),
            "audio_url": str(baseline.get("audio_url") or ""),
        }

    b_raw = rescue.get("b_track") if isinstance(rescue.get("b_track"), dict) else {}
    b_exists = bool(b_raw.get("exists"))
    b_engine = str(b_raw.get("engine") or "")
    b_text = str(b_raw.get("text") or "")
    if sensitive:
        out_b_track: dict[str, Any] = {
            "exists": b_exists,
            "engine": b_engine,
            "char_count": redact_text_meta(b_text),
        }
    else:
        out_b_track = {
            "exists": b_exists,
            "engine": b_engine,
            "text": b_text,
            "char_count": redact_text_meta(b_text),
        }
    channel_stats = (
        rescue.get("channel_stats") if isinstance(rescue.get("channel_stats"), dict) else {}
    )

    rng_info = range_with_tc(s0, s1)
    payload: dict[str, Any] = {
        "job_id": job_id,
        "reused_job": bool(from_job),
        "applied": bool(adopt_info),
        "engine": result.get("engine") or engine,
        "range": rng_info,
        "start_tc": rng_info["start_tc"],
        "end_tc": rng_info["end_tc"],
        "range_tc": rng_info["range_tc"],
        "channels": int(rescue.get("channels") or 0),
        "channel_stats": channel_stats,
        "elapsed": rescue.get("elapsed"),
        "candidate_count": len(out_candidates),
        "candidates": out_candidates,
        "baseline": out_baseline,
        "b_track": out_b_track,
    }
    if adopt_info:
        payload.update(adopt_info)
    if exports_list:
        payload["exports"] = exports_list
        payload["export"] = exports_list[0]
    if sensitive:
        payload["mode"] = "sensitive"
        payload["redacted"] = True

    rec = _recommend_rescue_action(
        out_candidates,
        channel_stats,
        sensitive=sensitive,
        job_id=job_id,
        adopted_id=str((adopt_info or {}).get("adopted") or ""),
        exported_track=",".join(e["track"] for e in exports_list) if exports_list else "",
        window_dur=max(0.0, float(s1) - float(s0)),
    )
    payload.update(rec)

    if args.json:
        json_out(payload)
        return payload

    qa_tag = " · 已同步消项 QA" if (adopt_info and adopt_info.get("qa_synced")) else ""
    status_tag = f"已采纳 {adopt_info['adopted']}{qa_tag}" if adopt_info else "只读候选（未写入）"
    stats_tag = ""
    if channel_stats:
        dom = channel_stats.get("dominant") or ""
        l_db = channel_stats.get("L_dbfs")
        r_db = channel_stats.get("R_dbfs")
        if r_db is None:
            stats_tag = f"  ·  单声道 {l_db}dB"
        else:
            stats_tag = f"  ·  主导耳 {dom} (L={l_db}dB / R={r_db}dB)"
    print(
        f"声道急救  {tc(s0)} → {tc(s1)}  ·  {status_tag}  ·  引擎 {payload['engine']}"
        f"  ·  {len(out_candidates)} 轨{stats_tag}"
        + ("  ·  [敏感脱敏]" if sensitive else "")
    )
    for item in out_candidates:
        flag = str((item.get("quality") or {}).get("flag") or "")
        flag_tag = f" [{flag}]" if flag else ""
        if sensitive:
            print(
                f"  {item['id']:<5} {item['label']}  "
                f"[已脱敏 · {item['cue_count']}条/{item['char_count']}字]{flag_tag}"
            )
        else:
            preview = str(item.get("text") or "").replace("\n", " / ") or "（没转出字）"
            print(f"  {item['id']:<5} {item['label']}  {preview}{flag_tag}")
    if sensitive:
        print(f"  当前稿  [已脱敏 · {out_baseline['char_count']}字]")
    else:
        base_preview = base_text.replace("\n", " / ") or "（无字幕）"
        print(f"  当前稿  {base_preview}")
        if b_exists:
            b_preview = b_text.replace("\n", " / ") or "（无字幕）"
            print(f"  B 轨    [{b_engine or 'alt'}] {b_preview}")
    if adopt_info:
        print(
            f"落盘状态  共 {adopt_info.get('session_cue_count')} 条"
            f"（+{adopt_info.get('inserted', 0)} / -{adopt_info.get('removed', 0)}）"
            f"  ·  检查点：{adopt_info.get('checkpoint_label') or '—'}（可用 kikusub undo 撤回）"
        )
    for exp in exports_list:
        print(
            f"导出音频  [{exp['track']}] {exp['exported_path']} ({exp['exported_size']} B)"
        )
    print(
        f"建议动作  {payload['next_action']}（{payload['recommended_track'] or '—'}）"
        f" · {payload['decision_reason']}"
    )
    return payload


def register_rescue_parser(
    sub: Any,
    child: Any,
    *,
    parse_timecode: Callable[[str], float],
    job_timeout: float,
    func: Callable[[Any, Any], dict],
) -> Any:
    rescue_p = sub.add_parser(
        "rescue",
        parents=[child],
        help="分声道 4 候选急救（L / R / M_lvl / M），支持切引擎与 --adopt 原子采纳",
    )
    rescue_p.add_argument(
        "--from",
        dest="start",
        type=parse_timecode,
        required=False,
        default=None,
        help="区间起始时间（秒或 MM:SS / HH:MM:SS）",
    )
    rescue_p.add_argument(
        "--to",
        dest="end",
        type=parse_timecode,
        required=False,
        default=None,
        help="区间结束时间（秒或 MM:SS / HH:MM:SS）",
    )
    rescue_p.add_argument(
        "--from-job",
        dest="from_job",
        default="",
        help="复用既有急救任务 ID（零重跑），配合 --adopt 或 --export-track 使用",
    )
    rescue_p.add_argument(
        "--engine",
        default="",
        help="引擎 key（日语: qwen/whisper；中文: firered；默认沿用当前主稿引擎，详见 kikusub project --json 的 engines）",
    )
    rescue_p.add_argument(
        "--adopt",
        default="",
        help="确认采纳的候选轨 ID（如 L / R / M_lvl / M）；不传时只读返回候选，不改写会话",
    )
    rescue_p.add_argument(
        "--export-track",
        dest="export_track",
        default="",
        help="在 Standard 模式下导出指定候选轨 WAV（支持逗号多轨如 L,R；单轨如 L / R / M_lvl / M）",
    )
    rescue_p.add_argument(
        "--token",
        default="",
        help="在 Standard 模式下直接按 16 位 hex audio_token 导出已落盘的候选音频",
    )
    rescue_p.add_argument(
        "--out",
        default="",
        help="配合 --export-track 或 --token 指定导出目标路径（默认落盘到 output_dir/clips/）",
    )
    rescue_p.add_argument(
        "--label",
        default="",
        help="配合 --adopt 写入统一历史的操作说明",
    )
    rescue_p.add_argument(
        "--timeout",
        type=float,
        default=job_timeout,
        help="等待秒数",
    )
    rescue_p.set_defaults(func=func)
    return rescue_p
