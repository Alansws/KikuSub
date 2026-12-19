"""`kikusub system` 与 `kikusub report` — 内存生命周期、存储、引擎参数与任务详报 CLI（纯 stdlib）。"""

from __future__ import annotations

import argparse
import urllib.parse

try:
    from tools.kikusub.cli_common import CliError, Client, _json_out, table
except ImportError:  # pragma: no cover
    from cli_common import CliError, Client, _json_out, table  # type: ignore[no-redef]


PRUNE_KEYS = [
    "regenerable",
    "audio_cache",
    "proxies",
    "fragments",
    "preview_cache",
    "thumbnails",
    "tts_cache",
    "traces",
    "diagnostics",
    "logs",
]


def cmd_system(client: Client, args) -> dict:
    action = str(getattr(args, "system_action", "") or "").strip()

    if action == "memory":
        payload = client.get("/api/system/memory")
        if args.json:
            _json_out(payload)
            return payload
        phys = payload.get("physical") or {}
        print(
            f"内存  RSS {payload.get('rss_mb', 0)} MB  ·  "
            f"可用 {phys.get('available_mb', '—')}/{phys.get('total_mb', '—')} MB  ·  "
            f"已加载模型 {payload.get('loaded_count', 0)}"
        )
        rows = [
            [
                str(r.get("key") or ""),
                str(r.get("label") or ""),
                "已加载" if r.get("loaded") else "未加载",
                "使用中" if r.get("in_use") else (f"{r.get('idle_remaining_s')}s" if r.get("idle_remaining_s") is not None else "—"),
            ]
            for r in (payload.get("loaded") or [])
        ]
        if rows:
            print(table(["槽位", "模型", "状态", "空闲倒计时"], rows))
        return payload

    if action == "release":
        payload = client.post(
            "/api/system/release-memory",
            {
                "include_local_llm": not bool(getattr(args, "no_llm", False)),
                "include_tts": not bool(getattr(args, "no_tts", False)),
            },
        )
        if args.json:
            _json_out(payload)
            return payload
        print(
            f"已释放内存  RSS {payload.get('rss_before_mb')} MB → {payload.get('rss_after_mb')} MB "
            f"（释放 {payload.get('freed_mb')} MB）"
        )
        return payload

    if action == "warmup":
        payload = client.post("/api/system/warmup", {})
        if args.json:
            _json_out(payload)
            return payload
        print(f"推理内核预热：{payload.get('state') or ('已启动' if payload.get('started') else '就绪')}")
        return payload

    if action == "unload-llm":
        payload = client.post(
            "/api/ai/local-model/unload",
            {"managed_only": bool(getattr(args, "managed_only", False))},
        )
        if args.json:
            _json_out(payload)
            return payload
        print(f"已卸载本地 LLM：{payload}")
        return payload

    if action == "storage":
        payload = client.get("/api/storage/usage")
        if args.json:
            _json_out(payload)
            return payload
        print(f"输出目录  {payload.get('output_dir') or '—'}")
        cats = payload.get("categories") or []
        if isinstance(cats, list) and cats:
            rows = [
                [
                    str(c.get("key") or ""),
                    str(c.get("label") or ""),
                    str(c.get("files", 0)),
                    f"{round(float(c.get('bytes', 0)) / (1024 * 1024), 2)} MB",
                    "可重建" if c.get("regenerable") else "受保护",
                ]
                for c in cats
            ]
            print(table(["Key", "分类", "文件数", "大小", "属性"], rows))
        return payload

    if action == "prune":
        payload = client.post("/api/storage/prune", {"key": str(args.key)})
        if args.json:
            _json_out(payload)
            return payload
        print(f"已清理 {payload.get('key')}：删除 {payload.get('removed', 0)} 个文件")
        return payload

    if action == "engines":
        payload = client.get("/api/engines")
        if args.json:
            _json_out(payload)
            return payload
        engines = payload.get("engines") or []
        rows = [
            [
                str(e.get("key") or ""),
                str(e.get("label") or e.get("short_label") or ""),
                "已就绪" if e.get("ready") or e.get("installed") else "未下载",
            ]
            for e in engines
        ]
        print(table(["Key", "引擎", "状态"], rows))
        return payload

    if action == "params":
        engine = str(getattr(args, "engine", "") or "").strip()
        payload = client.get("/api/params")
        if engine and isinstance(payload, dict) and isinstance(payload.get("engines"), dict):
            eng_map = payload["engines"]
            if engine in eng_map:
                payload = {"engine": engine, "params": eng_map[engine]}
        if args.json:
            _json_out(payload)
            return payload
        print(payload)
        return payload

    raise CliError(f"未知的 system 子命令：{action}")


def cmd_report(client: Client, args) -> dict:
    job_id = str(getattr(args, "job_id", "") or "").strip()
    path = "/api/report"
    if job_id:
        path += "?" + urllib.parse.urlencode({"job_id": job_id})
    payload = client.get(path)
    if args.json:
        _json_out(payload)
        return payload
    if payload.get("version") == 2 and isinstance(payload.get("readiness"), dict):
        rd = payload["readiness"]
        metrics = payload.get("metrics") or {}
        tr = metrics.get("translation") or {}
        print(f"工程体检  {payload.get('media_name') or '当前工程'}  ·  {rd.get('headline') or '—'}")
        print(
            f"字幕实况  {metrics.get('cue_count', 0)} 条 / {metrics.get('char_count', 0)} 字 / "
            f"平均语速 {metrics.get('avg_cps', 0.0)} 字/秒"
        )
        if tr.get("exists"):
            print(
                f"译文进度  {tr.get('lang') or 'zh-Hans'} · "
                f"已译 {tr.get('translated', 0)} / 漏翻 {tr.get('missing', 0)} / 过期 {tr.get('stale', 0)}"
            )
        print(f"问题汇总  硬阻断 {rd.get('blocker_count', 0)} 项 · 建议复核 {rd.get('advisory_count', 0)} 项")
        return payload
    print(f"任务详报  {payload.get('job_id') or '—'}  ·  {payload.get('out_filename') or '—'}")
    quality = payload.get("quality") or {}
    if quality:
        print(f"质检摘要  {quality}")
    return payload


def register_system_parser(sub, child: argparse.ArgumentParser, cmds: dict) -> None:
    sp = sub.add_parser("system", parents=[child], help="内存生命周期、存储清理与引擎参数查询")
    ssub = sp.add_subparsers(dest="system_action", required=True)

    ssub.add_parser("memory", parents=[child], help="查看本机内存与已加载模型槽位").set_defaults(func=cmds["cmd_system"])

    s_rel = ssub.add_parser("release", parents=[child], help="一键释放全部空闲模型与加速器缓存")
    s_rel.add_argument("--no-llm", action="store_true", help="不释放本地 LLM")
    s_rel.add_argument("--no-tts", action="store_true", help="不释放 TTS 音色模型")
    s_rel.set_defaults(func=cmds["cmd_system"])

    ssub.add_parser("warmup", parents=[child], help="按需预热推理内核").set_defaults(func=cmds["cmd_system"])

    s_ul = ssub.add_parser("unload-llm", parents=[child], help="卸载本机 LM Studio 模型实例")
    s_ul.add_argument("--managed-only", action="store_true", help="仅卸载由 KikuSub 托管加载的模型")
    s_ul.set_defaults(func=cmds["cmd_system"])

    ssub.add_parser("storage", parents=[child], help="查看 9 类存储目录占用").set_defaults(func=cmds["cmd_system"])

    s_pr = ssub.add_parser("prune", parents=[child], help="清理指定存储分类")
    s_pr.add_argument("--key", choices=PRUNE_KEYS, default="regenerable", help="清理分类（默认 regenerable）")
    s_pr.set_defaults(func=cmds["cmd_system"])

    ssub.add_parser("engines", parents=[child], help="列出可用 ASR 引擎与下载状态").set_defaults(func=cmds["cmd_system"])

    s_par = ssub.add_parser("params", parents=[child], help="查看引擎可调参数 Schema")
    s_par.add_argument("--engine", default="", help="可选：只查看指定引擎参数")
    s_par.set_defaults(func=cmds["cmd_system"])

    rp = sub.add_parser("report", parents=[child], help="读取最近一次或指定转写任务质检详报")
    rp.add_argument("--job-id", default="", help="可选：指定转写任务 ID")
    rp.set_defaults(func=cmds["cmd_report"])
