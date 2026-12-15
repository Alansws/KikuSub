"""个人词库的独立交互式 HTML 复习包与 Anki TSV 导出（P5，2026-12-15）。

只生成**单个零依赖 HTML 文件**：不引 CDN、不外链字体、不带统计脚本，所有
卡片与（可选的）原声切片内嵌在同一份文档里。安全口径三条：

1. 数据走 ``<script type="application/json">`` 的转义块（``<`` / ``>`` / ``&`` 与
   ``\\u2028`` / ``\\u2029`` 全部转义），任何 ``</script>`` / ``<!--`` 注入都失效；
2. 页面里所有正文一律通过 DOM ``textContent`` 写入，不拼 HTML 字符串；
3. 不出现任何 ``http://`` / ``https://`` 外链。

写盘 0600 与「正文不出 HTTP」由调用方（``server/routes_lexicon.py``）负责。
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import time
from pathlib import Path
from typing import Any, Iterable

from . import lexicon_audio

HTML_THEMES = ("washi", "midnight", "studio")
DEFAULT_THEME = "washi"
#: 内嵌原声后体积警戒线：超过时导出弹窗提示可关掉原声，仅导出词卡。
AUDIO_SIZE_WARN_BYTES = 20 * 1024 * 1024
#: 单条进度回导记录允许的字段（其余忽略，防止畸形载荷写脏卡片）。
PROGRESS_FIELDS = (
    "mastery", "stability_days", "difficulty", "lapses",
    "review_count", "next_review_at", "last_review_at",
)
SYNC_KIND = "kikusub_review_sync"
SYNC_VERSION = 1


def _json_for_script(value: Any) -> str:
    """把数据编码成可安全放进 ``<script>`` 的 JSON 文本。"""
    raw = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return (
        raw.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _card_row(card: Any, audio_map: dict[str, str]) -> dict:
    examples = []
    for item in getattr(card, "examples", None) or []:
        if not isinstance(item, dict):
            continue
        jp = str(item.get("jp") or "").strip()
        if not jp:
            continue
        row = {
            "jp": jp,
            "zh": str(item.get("zh") or ""),
            "source": str(item.get("source") or ""),
        }
        clip = str(item.get("audio_clip") or "").strip()
        if clip and clip in audio_map:
            row["audio"] = audio_map[clip]
        examples.append(row)
    return {
        "id": str(getattr(card, "id", "") or ""),
        "term": str(getattr(card, "term", "") or ""),
        "romaji": str(getattr(card, "romaji", "") or ""),
        "meaning": str(getattr(card, "meaning", "") or ""),
        "note": str(getattr(card, "note", "") or ""),
        "tags": list(getattr(card, "tags", None) or []),
        "examples": examples,
        "encounters": max(1, int(getattr(card, "encounters", 1) or 1)),
        "mastery": max(0, min(3, int(getattr(card, "mastery", 0) or 0))),
        "stability_days": float(getattr(card, "stability_days", 0.0) or 0.0),
        "difficulty": float(getattr(card, "difficulty", 0.3) or 0.3),
        "lapses": int(getattr(card, "lapses", 0) or 0),
        "review_count": int(getattr(card, "review_count", 0) or 0),
        "next_review_at": float(getattr(card, "next_review_at", 0.0) or 0.0),
        "last_review_at": float(getattr(card, "last_review_at", 0.0) or 0.0),
        "parent_id": str(getattr(card, "parent_id", "") or ""),
        "related_ids": list(getattr(card, "related_ids", None) or []),
    }


def _audio_data_uri(path: Path) -> str | None:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if not data:
        return None
    return "data:audio/ogg;base64," + base64.b64encode(data).decode("ascii")


def build_package(cards: Iterable[Any], *, embed_audio: bool = True, now: float | None = None) -> tuple[dict, dict]:
    """把词卡转换成本包内嵌的数据结构，返回 ``(payload, stats)``。"""
    rows = list(cards or ())
    audio_map: dict[str, str] = {}
    missing: list[str] = []
    if embed_audio:
        base = lexicon_audio.audio_dir()
        for card in rows:
            for item in getattr(card, "examples", None) or []:
                if not isinstance(item, dict):
                    continue
                clip = str(item.get("audio_clip") or "").strip()
                if not clip or clip in audio_map:
                    continue
                resolved = lexicon_audio.resolve_clip(clip, root=base)
                if resolved is None:
                    missing.append(clip)
                    continue
                uri = _audio_data_uri(resolved)
                if uri:
                    audio_map[clip] = uri
                else:
                    missing.append(clip)
    payload_cards = [_card_row(card, audio_map) for card in rows]
    stamp = time.time() if now is None else float(now)
    fingerprint = hashlib.sha1(
        json.dumps(
            [[row["id"], row["term"], row["meaning"], len(row["examples"])] for row in payload_cards],
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()[:12]
    audio_count = sum(1 for card in payload_cards for ex in card["examples"] if ex.get("audio"))
    payload = {
        "version": 1,
        "kind": "kikusub_lexicon_package",
        "exported_at": round(stamp, 3),
        "fingerprint": fingerprint,
        "audio_count": audio_count,
        "audio_missing": len(set(missing)),
        "cards": payload_cards,
    }
    return payload, {"cards": len(payload_cards), "audio_count": audio_count, "audio_missing": len(set(missing))}


def render_html(
    cards: Iterable[Any],
    *,
    theme: str = DEFAULT_THEME,
    embed_audio: bool = True,
    title: str = "个人词库复习包",
    now: float | None = None,
) -> tuple[str, dict]:
    """生成单文件 HTML 复习应用正文，返回 ``(html_text, stats)``。"""
    if theme not in HTML_THEMES:
        theme = DEFAULT_THEME
    payload, stats = build_package(cards, embed_audio=embed_audio, now=now)
    title_safe = html.escape(str(title or "个人词库复习包"), quote=True)
    body = _TEMPLATE
    body = body.replace("__TITLE__", title_safe)
    body = body.replace("__THEME__", theme)
    body = body.replace("__DATA__", _json_for_script(payload))
    stats = {
        **stats,
        "bytes": len(body.encode("utf-8")),
        "theme": theme,
        "embed_audio": bool(embed_audio),
        "fingerprint": payload["fingerprint"],
    }
    return body, stats


def anki_tsv(cards: Iterable[Any]) -> str:
    """Anki 原生 Tab 分隔导入文本：词条 / 罗马音 / 释义 / 例句HTML / 笔记 / 标签。"""
    lines = ["#separator:tab", "#html:true", "#tags column:6"]
    for card in cards or ():
        examples = []
        for item in getattr(card, "examples", None) or []:
            if not isinstance(item, dict):
                continue
            jp = str(item.get("jp") or "").strip()
            if not jp:
                continue
            zh = str(item.get("zh") or "").strip()
            source = str(item.get("source") or "").strip()
            chunk = f"<div>{html.escape(jp, quote=True)}"
            if source:
                chunk += f"<br><small>{html.escape(source, quote=True)}</small>"
            if zh:
                chunk += f"<br>{html.escape(zh, quote=True)}"
            chunk += "</div>"
            examples.append(chunk)
        tags = " ".join(
            "".join(ch for ch in str(tag) if not ch.isspace()) for tag in (getattr(card, "tags", None) or [])
        ).strip()
        def clean(value: Any) -> str:
            return " ".join(str(value or "").replace("\t", " ").split("\n")).strip()
        lines.append(
            "\t".join(
                [
                    clean(getattr(card, "term", "")),
                    clean(getattr(card, "romaji", "")),
                    clean(getattr(card, "meaning", "")),
                    "".join(examples).replace("\t", " ").replace("\n", " "),
                    clean(getattr(card, "note", "")),
                    tags,
                ]
            )
        )
    return "\n".join(lines) + "\n"


_TEMPLATE = r"""<!doctype html>
<html lang="zh-CN" data-theme="__THEME__">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>__TITLE__</title>
<style>
:root{--canvas:#f6f3ec;--panel:#fbf9f4;--raise:#fffdf9;--ink:#1f1a14;--ink2:#4d4438;--ink3:#8a7d6b;--line:#e3dbcc;--line2:#cfc3ad;--accent:#b23a27;--accent2:#355d78;--accent-soft:#f1ded7;--shadow:0 18px 50px rgba(60,40,20,.10),0 2px 6px rgba(60,40,20,.06);--radius:18px;--serif:"Hiragino Mincho ProN","YuMincho","Songti SC",serif;--sans:"Hiragino Sans","PingFang SC","YuGothic",system-ui,sans-serif;--mono:ui-monospace,"SF Mono",Menlo,monospace}
html[data-theme="midnight"]{--canvas:#14161c;--panel:#1b1f28;--raise:#222835;--ink:#eef1f7;--ink2:#c1c8d6;--ink3:#8791a5;--line:#2c3342;--line2:#3b455a;--accent:#86aefc;--accent2:#f0a96b;--accent-soft:#25324c;--shadow:0 22px 60px rgba(0,0,0,.45),0 1px 0 rgba(255,255,255,.04) inset}
html[data-theme="studio"]{--canvas:#ececf0;--panel:#f8f8fa;--raise:#ffffff;--ink:#1c1d21;--ink2:#4c4f58;--ink3:#868a95;--line:#dcdde3;--line2:#c5c8d1;--accent:#2f6fd0;--accent2:#b1511f;--accent-soft:#dde8fb;--shadow:0 16px 44px rgba(20,25,40,.12),0 1px 3px rgba(20,25,40,.08)}
*{box-sizing:border-box}
html,body{margin:0;min-height:100%}
body{background:var(--canvas);color:var(--ink);font-family:var(--sans);-webkit-font-smoothing:antialiased;line-height:1.55;transition:background .25s ease,color .25s ease}
body::before{content:"";position:fixed;inset:0;pointer-events:none;opacity:.5;background-image:radial-gradient(circle at 20% 0%,var(--accent-soft),transparent 55%),radial-gradient(circle at 100% 100%,var(--accent-soft),transparent 45%);z-index:0}
.app{position:relative;z-index:1;max-width:1040px;margin:0 auto;padding:28px 22px 56px}
header.top{display:flex;align-items:center;gap:14px;flex-wrap:wrap;margin-bottom:22px}
.brand{display:flex;flex-direction:column;gap:2px;flex:1 1 240px}
.brand h1{margin:0;font-family:var(--serif);font-size:26px;letter-spacing:.02em;font-weight:600}
.brand p{margin:0;color:var(--ink3);font-size:12.5px}
.tools{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
button{font:inherit;color:inherit;cursor:pointer;border:0;background:none}
.btn{display:inline-flex;align-items:center;gap:6px;padding:7px 13px;border-radius:999px;background:var(--raise);border:1px solid var(--line);font-size:13px;color:var(--ink2);transition:transform .12s ease,background .18s ease,border-color .18s ease}
.btn:hover{background:var(--accent-soft);border-color:var(--line2)}
.btn:active{transform:scale(.97)}
.btn.primary{background:var(--accent);color:#fff;border-color:transparent;font-weight:600}
.btn.ghost{background:transparent}
.btn.solid{background:var(--ink);color:var(--canvas)}
.theme-switch{display:inline-flex;background:var(--panel);border:1px solid var(--line);border-radius:999px;padding:3px}
.theme-switch button{padding:5px 11px;border-radius:999px;font-size:12px;color:var(--ink3)}
.theme-switch button[aria-pressed="true"]{background:var(--raise);color:var(--ink);box-shadow:0 1px 4px rgba(0,0,0,.08)}
nav.tabs{display:flex;gap:4px;background:var(--panel);border:1px solid var(--line);padding:4px;border-radius:14px;width:max-content;max-width:100%;overflow:auto;margin-bottom:20px}
nav.tabs button{padding:8px 18px;border-radius:10px;font-size:14px;color:var(--ink3);white-space:nowrap}
nav.tabs button[aria-selected="true"]{background:var(--raise);color:var(--ink);font-weight:600;box-shadow:0 1px 3px rgba(0,0,0,.08)}
section.view{display:none}
section.view.active{display:block;animation:rise .26s ease both}
@keyframes rise{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:var(--radius);box-shadow:var(--shadow)}
.config{display:flex;flex-wrap:wrap;gap:10px 16px;align-items:center;padding:14px 16px;margin-bottom:16px}
.field{display:flex;align-items:center;gap:7px;font-size:12.5px;color:var(--ink3)}
select,input[type="search"]{font:inherit;font-size:13px;color:var(--ink);background:var(--raise);border:1px solid var(--line);border-radius:9px;padding:6px 9px;outline:none}
select:focus,input:focus{border-color:var(--accent)}
.progress-line{flex:1 1 160px;min-width:120px;height:4px;border-radius:99px;background:var(--line);overflow:hidden}
.progress-line i{display:block;height:100%;background:var(--accent);border-radius:99px;transition:width .3s ease}
.study-wrap{display:grid;grid-template-columns:minmax(0,1fr) 260px;gap:18px;align-items:start}
.card{position:relative;padding:34px 34px 28px;min-height:380px;display:flex;flex-direction:column;gap:20px}
.card .meta{display:flex;justify-content:space-between;color:var(--ink3);font-size:12px;font-family:var(--mono)}
.term{font-family:var(--serif);font-size:clamp(34px,6vw,54px);line-height:1.2;letter-spacing:.03em;font-weight:600;word-break:break-word}
.romaji{font-family:var(--mono);color:var(--ink3);font-size:14px;letter-spacing:.04em}
.front-body{flex:1;display:flex;flex-direction:column;justify-content:center;gap:14px;min-height:160px}
.meaning-front{font-size:24px;color:var(--ink);font-weight:600}
.hint{color:var(--ink3);font-size:14px;margin:0}
.answer{display:none;gap:16px;flex-direction:column;border-top:1px solid var(--line);padding-top:18px;animation:rise .22s ease both}
.answer.open{display:flex}
.answer .m{font-size:17px;font-weight:600}
.note{color:var(--ink2);font-size:13.5px;white-space:pre-wrap;background:var(--accent-soft);border-radius:12px;padding:10px 12px;margin:0}
.ex{border-left:2px solid var(--line2);padding-left:12px;display:flex;flex-direction:column;gap:4px}
.ex .jp{font-family:var(--serif);font-size:17px}
.ex .zh{color:var(--ink2);font-size:13px}
.ex .src{color:var(--ink3);font-size:11.5px;font-family:var(--mono)}
mark{background:transparent;color:var(--accent);font-weight:700;box-shadow:inset 0 -0.28em 0 var(--accent-soft)}
.blank{display:inline-block;min-width:3.2em;border-bottom:2px solid var(--accent);color:transparent}
.tagrow{display:flex;flex-wrap:wrap;gap:6px}
.tag{font-size:11.5px;padding:2px 9px;border-radius:999px;background:var(--accent-soft);color:var(--accent)}
.audio-btn{border:1px solid var(--line);border-radius:999px;padding:3px 9px;font-size:11.5px;color:var(--ink2);background:var(--raise)}
.wave{display:flex;gap:4px;align-items:center;justify-content:center;height:54px}
.wave i{display:block;width:5px;border-radius:3px;background:var(--accent);opacity:.75}
.grades{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-top:6px}
.grade{padding:11px 6px;border-radius:12px;border:1px solid var(--line);background:var(--raise);display:flex;flex-direction:column;align-items:center;gap:2px;transition:transform .12s ease,border-color .18s ease}
.grade:hover{border-color:var(--accent);transform:translateY(-1px)}
.grade b{font-size:13.5px}
.grade span{font-size:11px;color:var(--ink3);font-family:var(--mono)}
.grade.g1{border-color:var(--accent)}
.side{display:flex;flex-direction:column;gap:14px}
.side .panel{padding:16px}
.side h3{margin:0 0 8px;font-size:13px;color:var(--ink3);font-weight:600;letter-spacing:.04em}
.stat{display:flex;justify-content:space-between;font-size:13px;padding:4px 0;color:var(--ink2)}
.stat b{font-family:var(--mono);color:var(--ink)}
.report{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin:14px 0}
.metric{background:var(--raise);border:1px solid var(--line);border-radius:14px;padding:16px;text-align:center}
.metric b{display:block;font-size:28px;font-family:var(--mono);color:var(--ink)}
.metric span{font-size:12px;color:var(--ink3)}
.families{display:flex;flex-direction:column;gap:16px}
.family{padding:20px 22px}
.family-head{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.family-head .root{font-family:var(--serif);font-size:26px;font-weight:600}
.family-head .act{margin-left:auto}
.child{margin:14px 0 0 12px;padding:10px 0 10px 18px;border-left:2px solid var(--line);position:relative;display:flex;align-items:baseline;gap:10px;flex-wrap:wrap}
.child::before{content:"";position:absolute;left:-2px;top:22px;width:14px;height:2px;background:var(--line)}
.child .ct{font-family:var(--serif);font-size:19px}
.child .new{color:var(--accent)}
.child .cm{color:var(--ink3);font-size:13px}
.related{margin-top:12px;display:flex;gap:6px;flex-wrap:wrap;align-items:center;font-size:12px;color:var(--ink3)}
.browse-bar{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-bottom:16px}
.browse-bar input[type="search"]{flex:1 1 220px;padding:9px 12px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:12px}
.lex-card{padding:16px 18px;border-radius:16px;display:flex;flex-direction:column;gap:6px;position:relative;overflow:hidden}
.lex-card .t{font-family:var(--serif);font-size:22px;font-weight:600;word-break:break-word}
.lex-card .r{font-family:var(--mono);font-size:12px;color:var(--ink3)}
.lex-card .m{font-size:13.5px;color:var(--ink2)}
.lex-card .foot{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:4px;font-size:11.5px;color:var(--ink3)}
.mastery{display:inline-flex;gap:3px}
.mastery i{width:6px;height:6px;border-radius:99px;background:var(--line2)}
.mastery i.on{background:var(--accent)}
.list .lex-card{display:grid;grid-template-columns:minmax(120px,1.2fr) minmax(80px,1fr) 2fr auto;align-items:center;gap:14px;padding:12px 16px}
.list .lex-card .t{font-size:17px}
.list .lex-card .foot{margin:0}
body.mask-zh .lex-card .m,body.mask-zh .lex-card .ex{filter:blur(7px);opacity:.5;user-select:none}
body.mask-jp .lex-card .t,body.mask-jp .lex-card .r{filter:blur(7px);opacity:.5;user-select:none}
.lex-card.revealed .m,.lex-card.revealed .t,.lex-card.revealed .r{filter:none;opacity:1}
.empty{padding:40px 20px;text-align:center;color:var(--ink3);font-size:14px}
.footer-note{margin-top:26px;text-align:center;color:var(--ink3);font-size:11.5px}
kbd{font-family:var(--mono);font-size:11px;border:1px solid var(--line);border-radius:5px;padding:1px 5px;color:var(--ink3);background:var(--raise)}
@media(max-width:820px){.study-wrap{grid-template-columns:1fr}.side{flex-direction:row;flex-wrap:wrap}.side .panel{flex:1 1 200px}.card{padding:24px 20px;min-height:330px}.grades{grid-template-columns:repeat(2,1fr)}.list .lex-card{grid-template-columns:1fr;gap:4px}.app{padding:18px 14px 40px}}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
</style>
</head>
<body>
<div class="app">
<header class="top">
  <div class="brand">
    <h1>__TITLE__</h1>
    <p id="subtitle"></p>
  </div>
  <div class="tools">
    <div class="theme-switch" role="group" aria-label="主题">
      <button type="button" data-theme-btn="washi" aria-pressed="false">和纸</button>
      <button type="button" data-theme-btn="midnight" aria-pressed="false">暗夜</button>
      <button type="button" data-theme-btn="studio" aria-pressed="false">浅灰</button>
    </div>
    <button type="button" class="btn" id="export-progress">导出复习进度</button>
  </div>
</header>
<nav class="tabs" role="tablist" aria-label="视图">
  <button type="button" role="tab" data-tab="study" aria-selected="true">沉浸复习</button>
  <button type="button" role="tab" data-tab="families" aria-selected="false">词族图谱</button>
  <button type="button" role="tab" data-tab="browse" aria-selected="false">画廊速查</button>
</nav>
<section class="view active" id="view-study" data-view="study">
  <div class="panel config">
    <label class="field">范围 <select id="f-film"><option value="">全部影片</option></select></label>
    <label class="field"><select id="f-tag"><option value="">全部标签</option></select></label>
    <label class="field">题型 <select id="f-type"><option value="recognize">认读（日→中）</option><option value="recall">回忆（中→日）</option><option value="listening">听音辨词</option><option value="cloze">例句挖空</option></select></label>
    <label class="field">只刷 <select id="f-scope"><option value="">全部词卡</option><option value="due">今日到期</option><option value="repeated">高频 ×2</option><option value="unmastered">待掌握</option></select></label>
    <div class="progress-line"><i id="progress-bar" style="width:0%"></i></div>
  </div>
  <div class="study-wrap">
    <div class="panel card" id="study-card">
      <div class="meta"><span id="card-count"></span><span id="card-status"></span></div>
      <div id="study-content"></div>
      <div id="study-actions"></div>
    </div>
    <aside class="side">
      <div class="panel">
        <h3>本轮</h3>
        <div class="stat">已完成 <b id="stat-answered">0</b></div>
        <div class="stat">一次通过率 <b id="stat-first">0%</b></div>
        <div class="stat">错题 <b id="stat-wrong">0</b></div>
        <div class="stat">本地进度 <b id="stat-saved">0</b></div>
      </div>
      <div class="panel">
        <h3>快捷键</h3>
        <p class="hint"><kbd>Space</kbd> 翻面 · <kbd>1</kbd>–<kbd>4</kbd> 评分<br><kbd>R</kbd> 重听 · <kbd>Z</kbd> 撤回<br>进度自动保存在本机浏览器</p>
      </div>
    </aside>
  </div>
</section>
<section class="view" id="view-families" data-view="families"></section>
<section class="view" id="view-browse" data-view="browse">
  <div class="panel browse-bar" style="padding:12px 14px">
    <input type="search" id="b-search" placeholder="搜索日语 / 罗马音 / 中文 / 笔记…">
    <select id="b-film"><option value="">全部影片</option></select>
    <select id="b-tag"><option value="">全部标签</option></select>
    <select id="b-mastery"><option value="">全部掌握度</option><option value="0">未掌握</option><option value="1">初识</option><option value="2">熟悉</option><option value="3">熟练</option></select>
    <button type="button" class="btn" id="b-mask">遮中文</button>
    <button type="button" class="btn ghost" id="b-view">列表</button>
  </div>
  <div id="browse-list"></div>
</section>
<div class="footer-note">离线单文件复习包 · 零外链 · 进度保存在本机浏览器 localStorage</div>
</div>
<script id="lex-data" type="application/json">__DATA__</script>
<script>
(function(){
"use strict";
var DATA = JSON.parse(document.getElementById("lex-data").textContent || "{}");
var CARDS = Array.isArray(DATA.cards) ? DATA.cards : [];
var FP = String(DATA.fingerprint || "pkg");
var STORE_KEY = "kikusub_review_offline_v1_" + FP;
var THEME_KEY = "kikusub_lexicon_theme";
var GRADES = [1,2,3,4];
var GRADE_NAMES = {1:"没记住",2:"模糊",3:"记住了",4:"秒懂"};
var state = { theme: "washi", tab: "study", queue: [], index: 0, flipped: false, answered: 0, firstPass: 0, wrong: [], undo: [], dist: {1:0,2:0,3:0,4:0}, filter: { film:"", tag:"", type:"recognize", scope:"" }, browse: { q:"", film:"", tag:"", mastery:"", mask:0, list:false }, progress: {} };

function clone(x){ return JSON.parse(JSON.stringify(x)); }
function el(tag, cls, text){
  var node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}
function clear(node){ while (node && node.firstChild) node.removeChild(node.firstChild); }
function now(){ return Date.now() / 1000; }
function round4(v){ return Math.round(v * 10000) / 10000; }
function fold(text){
  return String(text || "").normalize("NFKC").replace(/[ぁ-ん]/g, function(ch){ return String.fromCharCode(ch.charCodeAt(0) + 0x60); }).replace(/[\s\-・]/g, "").toLowerCase();
}
function filmName(src){
  var text = String(src || "").trim();
  if (!text) return "";
  var stripped = text.replace(/\s+\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?$/, "").trim();
  if (!stripped) return text;
  return stripped.replace(/\.(mp4|mkv|mov|avi|wmv|flv|webm|m4v|ts|m2ts|mp3|wav|flac|m4a|aac|ogg|opus|aiff?)$/i, "").trim() || stripped;
}
function ensureSrs(card){
  var mastery = Math.max(0, Math.min(3, Math.trunc(Number(card.mastery) || 0)));
  var stability = Number(card.stability_days);
  if (!(stability >= 0)) stability = [0,1,3,7][mastery];
  var diff = Number(card.difficulty);
  if (!Number.isFinite(diff)) diff = 0.3;
  return { mastery: mastery, stability_days: Math.max(0, stability), difficulty: Math.max(0, Math.min(1, diff)), lapses: Math.max(0, Math.trunc(Number(card.lapses) || 0)), review_count: Math.max(0, Math.trunc(Number(card.review_count) || 0)), next_review_at: Number(card.next_review_at) || 0, last_review_at: Number(card.last_review_at) || 0 };
}
function gradeCard(card, grade, stamp){
  var s = ensureSrs(card), mastery = s.mastery, stability = s.stability_days, diff = s.difficulty, lapses = s.lapses, nextAt;
  if (grade === 1){ mastery = 0; stability = 0; lapses += 1; nextAt = stamp; }
  else if (grade === 2){ mastery = Math.max(1, mastery); stability = Math.max(1, stability * 0.8); nextAt = stamp + stability * 86400; }
  else if (grade === 3){ mastery = Math.min(3, mastery + 1); var l3 = [1,3,7,15,30,60]; var t3 = l3[Math.min(5, Math.max(0, mastery - 1))]; var a3 = 1 - 0.25 * diff; stability = stability > 0 ? Math.max(stability * 1.6, t3 * a3) : t3 * a3; stability = Math.max(1, Math.min(365, stability)); nextAt = stamp + stability * 86400; }
  else { mastery = Math.min(3, mastery + 1); var l4 = [4,10,24,60]; var t4 = l4[Math.min(3, Math.max(0, mastery - 1))]; var a4 = 1 - 0.2 * diff; stability = Math.max(stability, t4 * a4); stability = Math.max(1, Math.min(365, stability)); nextAt = stamp + stability * 86400; }
  return { mastery: Math.trunc(mastery), stability_days: round4(stability), difficulty: round4(diff), lapses: Math.trunc(lapses), review_count: s.review_count + 1, next_review_at: round4(nextAt), last_review_at: round4(stamp) };
}
function previewIntervals(card, stamp){
  var out = {};
  GRADES.forEach(function(g){
    if (g === 1){ out[g] = "本轮重测"; return; }
    var row = gradeCard(card, g, stamp);
    out[g] = Math.max(1, Math.floor((row.next_review_at - stamp) / 86400 + 0.5)) + " 天";
  });
  return out;
}
function isDue(card, stamp){ var at = Number(card.next_review_at) || 0; return at <= 0 || at <= stamp; }
function cardById(id){ for (var i=0;i<CARDS.length;i++) if (CARDS[i].id === id) return CARDS[i]; return null; }
function cardFilms(card){
  var out = [];
  (card.examples || []).forEach(function(ex){ var n = filmName(ex.source); if (n && out.indexOf(n) < 0) out.push(n); });
  return out;
}
function allFilms(){
  var set = [];
  CARDS.forEach(function(card){ cardFilms(card).forEach(function(f){ if (set.indexOf(f) < 0) set.push(f); }); });
  return set.sort();
}
function allTags(){
  var set = [];
  CARDS.forEach(function(card){ (card.tags || []).forEach(function(t){ if (set.indexOf(t) < 0) set.push(t); }); });
  return set.sort();
}

function loadProgress(){
  try {
    var raw = localStorage.getItem(STORE_KEY);
    if (!raw) return {};
    var parsed = JSON.parse(raw);
    if (!parsed || parsed.kind !== "kikusub_review_sync" || !Array.isArray(parsed.records)) return {};
    var out = {};
    parsed.records.forEach(function(row){ if (row && row.id) out[row.id] = row; });
    return out;
  } catch (e){ return {}; }
}
function saveProgress(){
  try { localStorage.setItem(STORE_KEY, JSON.stringify(progressDoc())); } catch (e) {}
}
function progressDoc(){
  var records = [];
  CARDS.forEach(function(card){
    if (!state.progress[card.id]) return;
    var s = ensureSrs(card);
    records.push({ id: card.id, mastery: s.mastery, stability_days: s.stability_days, difficulty: s.difficulty, lapses: s.lapses, review_count: s.review_count, next_review_at: s.next_review_at, last_review_at: s.last_review_at });
  });
  return { version: 1, kind: "kikusub_review_sync", fingerprint: FP, exported_at: Math.floor(now()), records: records };
}
function applyLocalProgress(){
  var saved = loadProgress();
  Object.keys(saved).forEach(function(id){
    var card = cardById(id);
    if (!card) return;
    var row = saved[id];
    state.progress[id] = row;
    if (Number(row.last_review_at || 0) > Number(card.last_review_at || 0)){
      card.mastery = row.mastery;
      card.stability_days = row.stability_days;
      card.difficulty = row.difficulty;
      card.lapses = row.lapses;
      card.review_count = row.review_count;
      card.next_review_at = row.next_review_at;
      card.last_review_at = row.last_review_at;
    }
  });
}
function persistCard(card){
  var s = ensureSrs(card);
  state.progress[card.id] = { id: card.id, mastery: s.mastery, stability_days: s.stability_days, difficulty: s.difficulty, lapses: s.lapses, review_count: s.review_count, next_review_at: s.next_review_at, last_review_at: s.last_review_at };
  saveProgress();
  var savedEl = document.getElementById("stat-saved");
  if (savedEl) savedEl.textContent = String(Object.keys(state.progress).length);
}

function applyTheme(name){
  if (["washi","midnight","studio"].indexOf(name) < 0) name = "washi";
  state.theme = name;
  document.documentElement.setAttribute("data-theme", name);
  try { localStorage.setItem(THEME_KEY, name); } catch (e) {}
  document.querySelectorAll("[data-theme-btn]").forEach(function(btn){
    btn.setAttribute("aria-pressed", btn.getAttribute("data-theme-btn") === name ? "true" : "false");
  });
}

function setTab(name){
  state.tab = name;
  document.querySelectorAll("[data-tab]").forEach(function(btn){
    btn.setAttribute("aria-selected", btn.getAttribute("data-tab") === name ? "true" : "false");
  });
  document.querySelectorAll("[data-view]").forEach(function(view){
    view.classList.toggle("active", view.getAttribute("data-view") === name);
  });
  if (name === "families") renderFamilies();
  if (name === "browse") renderBrowse();
  if (name === "study") renderStudy();
}

function buildQueue(){
  var stamp = now(), f = state.filter;
  var list = CARDS.filter(function(card){
    if (f.film && cardFilms(card).indexOf(f.film) < 0) return false;
    if (f.tag && (card.tags || []).indexOf(f.tag) < 0) return false;
    if (f.scope === "due" && !isDue(card, stamp)) return false;
    if (f.scope === "repeated" && Math.max(1, Number(card.encounters || 1)) < 2) return false;
    if (f.scope === "unmastered" && ensureSrs(card).mastery >= 3) return false;
    return true;
  });
  list.sort(function(a, b){
    var sa = ensureSrs(a), sb = ensureSrs(b);
    if (f.scope === "") { if (isDue(a, stamp) !== isDue(b, stamp)) return isDue(a, stamp) ? -1 : 1; }
    if ((sa.lapses > 0) !== (sb.lapses > 0)) return sa.lapses > 0 ? -1 : 1;
    var na = sa.next_review_at || stamp, nb = sb.next_review_at || stamp;
    if (na !== nb) return na - nb;
    return String(a.id).localeCompare(String(b.id));
  });
  state.queue = list.map(function(card){ return card.id; });
  state.index = 0;
  state.flipped = false;
  state.answered = 0;
  state.firstPass = 0;
  state.wrong = [];
  state.undo = [];
  state.dist = {1:0,2:0,3:0,4:0};
}
function currentCard(){ return state.index < state.queue.length ? cardById(state.queue[state.index]) : null; }
function highlightParts(text, term){
  var out = [], source = String(text || ""), needle = String(term || "").trim();
  if (!needle) return [{ text: source, hit: false }];
  var map = [], chars = [], i, k, piece;
  for (i=0;i<source.length;i++){ piece = fold(source[i]); for (k=0;k<piece.length;k++){ chars.push(piece[k]); map.push(i); } }
  var hay = chars.join(""), target = fold(needle), cursor = 0, at = hay.indexOf(target);
  while (at >= 0){
    var start = map[at], end = map[at + target.length - 1] + 1;
    if (start > cursor) out.push({ text: source.slice(cursor, start), hit: false });
    out.push({ text: source.slice(start, end), hit: true });
    cursor = end;
    at = hay.indexOf(target, at + target.length);
  }
  if (cursor < source.length) out.push({ text: source.slice(cursor), hit: false });
  return out.length ? out : [{ text: source, hit: false }];
}
function appendHighlighted(parent, text, term, asCloze){
  highlightParts(text, term).forEach(function(part){
    if (part.hit){
      if (asCloze){ parent.appendChild(el("span", "blank", "____")); }
      else { var mark = el("mark", "", part.text); parent.appendChild(mark); }
    } else parent.appendChild(el("span", "", part.text));
  });
}
function firstClozeExample(card){
  var rows = card.examples || [];
  for (var i=0;i<rows.length;i++){
    var hit = highlightParts(rows[i].jp || "", card.term || "").some(function(p){ return p.hit; });
    if (hit) return rows[i];
  }
  return rows.length ? rows[0] : null;
}
function effectiveType(card){
  var req = state.filter.type;
  if (req === "cloze"){
    var ex = firstClozeExample(card);
    if (!ex || !highlightParts(ex.jp || "", card.term || "").some(function(p){ return p.hit; })) return "recognize";
    return "cloze";
  }
  if (req === "recall" && !String(card.meaning || "").trim()) return "recognize";
  return req;
}

var audioNode = null;
function stopAudio(){ if (audioNode){ try { audioNode.pause(); audioNode.currentTime = 0; } catch (e) {} audioNode = null; } if (window.speechSynthesis) { try { window.speechSynthesis.cancel(); } catch (e) {} } }
function speak(text){
  var value = String(text || "").trim();
  if (!value) return;
  if (!("speechSynthesis" in window)) return;
  try {
    window.speechSynthesis.cancel();
    var u = new SpeechSynthesisUtterance(value);
    u.lang = "ja-JP";
    u.rate = 0.9;
    window.speechSynthesis.speak(u);
  } catch (e) {}
}
function playExample(example, fallbackText, onFail){
  if (example && example.audio){
    stopAudio();
    audioNode = new Audio(example.audio);
    var fallback = function(){ audioNode = null; if (onFail) onFail(); else speak(fallbackText || example.jp || ""); };
    audioNode.onerror = fallback;
    var p = audioNode.play();
    if (p && p.catch) p.catch(fallback);
    return;
  }
  if (onFail) onFail(); else speak(fallbackText || (example && example.jp) || "");
}
function playTerm(card){
  var ex = (card.examples || [])[0];
  if (ex && ex.audio) playExample(ex, card.term, function(){ speak(card.term); });
  else speak(card.term);
}

function renderStudy(){
  var host = document.getElementById("study-content"), acts = document.getElementById("study-actions");
  var countEl = document.getElementById("card-count"), statusEl = document.getElementById("card-status");
  var bar = document.getElementById("progress-bar");
  var answeredEl = document.getElementById("stat-answered"), firstEl = document.getElementById("stat-first"), wrongEl = document.getElementById("stat-wrong"), savedEl = document.getElementById("stat-saved");
  if (!host || !acts) return;
  clear(host); clear(acts);
  if (answeredEl) answeredEl.textContent = String(state.answered);
  if (firstEl) firstEl.textContent = (state.answered ? Math.round(state.firstPass / state.answered * 100) : 0) + "%";
  if (wrongEl) wrongEl.textContent = String(state.wrong.length);
  if (savedEl) savedEl.textContent = String(Object.keys(state.progress).length);
  if (bar) bar.style.width = (state.queue.length ? Math.round(state.index / state.queue.length * 100) : 0) + "%";
  var card = currentCard();
  if (!card){
    if (countEl) countEl.textContent = "本轮完成";
    if (statusEl) statusEl.textContent = "";
    var done = el("div", "empty", state.queue.length ? "这一轮已经刷完。" : "当前筛选下没有词卡。");
    host.appendChild(done);
    var report = el("div", "report");
    [["已完成", state.answered], ["一次通过率", (state.answered ? Math.round(state.firstPass / state.answered * 100) : 0) + "%"], ["错题", state.wrong.length]].forEach(function(pair){
      var m = el("div", "metric"); m.appendChild(el("b", "", pair[1])); m.appendChild(el("span", "", pair[0])); report.appendChild(m);
    });
    host.appendChild(report);
    var distWrap = el("div", "");
    GRADES.forEach(function(g){
      var row = el("div", "stat"); row.appendChild(el("span", "", g + " · " + GRADE_NAMES[g])); row.appendChild(el("b", "", state.dist[g])); distWrap.appendChild(row);
    });
    host.appendChild(distWrap);
    if (state.wrong.length){
      var wrongBtn = el("button", "btn", "只重刷这 " + state.wrong.length + " 个错词");
      wrongBtn.type = "button";
      wrongBtn.addEventListener("click", function(){ state.queue = state.wrong.slice(); state.index = 0; state.flipped = false; state.answered = 0; state.firstPass = 0; state.wrong = []; state.undo = []; state.dist = {1:0,2:0,3:0,4:0}; renderStudy(); });
      acts.appendChild(wrongBtn);
    }
    var again = el("button", "btn primary", "再来一轮"); again.type = "button";
    again.addEventListener("click", function(){ buildQueue(); renderStudy(); });
    acts.appendChild(again);
    return;
  }
  if (countEl) countEl.textContent = (state.index + 1) + " / " + state.queue.length;
  if (statusEl) statusEl.textContent = state.undo.length ? "Z 可撤回上一张评分" : "";
  var type = effectiveType(card), srs = ensureSrs(card);
  var front = el("div", "front-body");
  if (!state.flipped){
    if (type === "cloze"){
      var ex = firstClozeExample(card);
      var line = el("div", "term"); if (ex) appendHighlighted(line, ex.jp || "", card.term || "", true);
      front.appendChild(line);
      if (card.romaji) front.appendChild(el("div", "romaji", card.romaji));
    } else if (type === "recall"){
      front.appendChild(el("div", "meaning-front", card.meaning || "（这张还没写释义）"));
      var hintEx = firstClozeExample(card);
      if (hintEx){ var hp = el("p", "hint"); appendHighlighted(hp, hintEx.jp || "", card.term || "", true); front.appendChild(hp); }
    } else if (type === "listening"){
      var wave = el("div", "wave"); for (var i=0;i<11;i++){ var b = el("i"); b.style.height = (10 + ((i * 7) % 30)) + "px"; wave.appendChild(b); } front.appendChild(wave);
      var replay = el("button", "btn primary", "重听（R）"); replay.type = "button";
      replay.addEventListener("click", function(){ playTerm(card); }); front.appendChild(replay);
      front.appendChild(el("p", "hint", "只凭发音回忆这个词的写法与意思"));
    } else {
      front.appendChild(el("div", "term", card.term));
      if (card.romaji) front.appendChild(el("div", "romaji", card.romaji));
      var hintLine = firstClozeExample(card);
      if (hintLine){ var p = el("p", "hint"); p.appendChild(el("span", "src", hintLine.source || "")); front.appendChild(p); }
    }
    host.appendChild(front);
    var flip = el("button", "btn primary", "看答案  Space"); flip.type = "button";
    flip.addEventListener("click", function(){ state.flipped = true; renderStudy(); });
    acts.appendChild(flip);
    if (type === "listening") playTerm(card);
    return;
  }
  host.appendChild(el("div", "term", card.term));
  if (card.romaji) host.appendChild(el("div", "romaji", card.romaji));
  var answer = el("div", "answer open");
  answer.appendChild(el("div", "m", card.meaning || "（这张还没写释义）"));
  if (card.note){ answer.appendChild(el("p", "note", card.note)); }
  if ((card.tags || []).length){
    var tags = el("div", "tagrow"); (card.tags || []).forEach(function(t){ tags.appendChild(el("span", "tag", t)); }); answer.appendChild(tags);
  }
  (card.examples || []).forEach(function(ex){
    var box = el("div", "ex");
    var jp = el("div", "jp"); appendHighlighted(jp, ex.jp || "", card.term || "", false); box.appendChild(jp);
    if (ex.zh) box.appendChild(el("div", "zh", ex.zh));
    var foot = el("div", "src");
    if (ex.source) foot.appendChild(el("span", "", ex.source + " · "));
    var btn = el("button", "audio-btn", ex.audio ? "原声" : "朗读"); btn.type = "button";
    btn.addEventListener("click", function(){ playExample(ex, ex.jp || ""); });
    foot.appendChild(btn);
    box.appendChild(foot); answer.appendChild(box);
  });
  var famRow = el("div", "related");
  var parentCard = card.parent_id ? cardById(card.parent_id) : null;
  var childCards = CARDS.filter(function(c){ return c.parent_id === card.id && c.id !== card.id; });
  var relCards = (card.related_ids || []).map(cardById).filter(Boolean);
  if (parentCard || childCards.length || relCards.length){
    if (parentCard){
      famRow.appendChild(el("span", "", "母词"));
      var pb = el("button", "tag", parentCard.term); pb.type = "button";
      pb.addEventListener("click", function(){ openCardInStudy(parentCard.id); });
      famRow.appendChild(pb);
    }
    if (childCards.length){
      famRow.appendChild(el("span", "", "衍生"));
      childCards.slice(0, 4).forEach(function(ch){
        var cb = el("button", "tag", ch.term); cb.type = "button";
        cb.addEventListener("click", function(){ openCardInStudy(ch.id); });
        famRow.appendChild(cb);
      });
    }
    if (relCards.length){
      famRow.appendChild(el("span", "", "关联"));
      relCards.slice(0, 4).forEach(function(rc){
        var rb = el("button", "tag", rc.term); rb.type = "button";
        rb.addEventListener("click", function(){ openCardInStudy(rc.id); });
        famRow.appendChild(rb);
      });
    }
    answer.appendChild(famRow);
  }
  host.appendChild(answer);
  var stamp = now(), preview = previewIntervals(card, stamp);
  var grades = el("div", "grades");
  GRADES.forEach(function(g){
    var btn = el("button", "grade g" + g); btn.type = "button";
    btn.appendChild(el("b", "", GRADE_NAMES[g]));
    btn.appendChild(el("span", "", preview[g]));
    btn.addEventListener("click", function(){ grade(g); });
    grades.appendChild(btn);
  });
  acts.appendChild(grades);
}

function grade(g){
  var card = currentCard(); if (!card) return;
  var beforeOrder = state.queue.slice(), beforeIndex = state.index;
  var beforeFirstPass = state.firstPass, beforeWrong = state.wrong.slice();
  var beforeCard = clone(card);
  var wasSeen = state.undo.some(function(u){ return u.cardId === card.id; });
  var stamp = now(), result = gradeCard(card, g, stamp);
  Object.keys(result).forEach(function(k){ card[k] = result[k]; });
  persistCard(card);
  state.dist[g] += 1; state.answered += 1;
  if (g === 1){
    if (state.wrong.indexOf(card.id) < 0) state.wrong.push(card.id);
    // 把没记住的词插回 3–5 张之后，本轮末尾之前一定会重测（splice 后下一张自动补位到 index）。
    state.queue.splice(state.index, 1);
    var at = Math.min(state.queue.length, state.index + 3);
    state.queue.splice(at, 0, card.id);
  } else {
    if (!wasSeen && state.wrong.indexOf(card.id) < 0) state.firstPass += 1;
    state.index += 1;
  }
  state.undo.push({
    cardId: card.id, order: beforeOrder, index: beforeIndex, card: beforeCard, grade: g,
    beforeFirstPass: beforeFirstPass, beforeWrong: beforeWrong
  });
  if (state.undo.length > 50) state.undo.shift();
  state.flipped = false;
  if (state.index >= state.queue.length){ state.index = state.queue.length; }
  renderStudy();
}
function undoGrade(){
  var entry = state.undo.pop(); if (!entry) return;
  var card = cardById(entry.cardId); if (!card) return;
  Object.keys(entry.card).forEach(function(k){ card[k] = entry.card[k]; });
  var s = ensureSrs(card);
  state.progress[card.id] = { id: card.id, mastery: s.mastery, stability_days: s.stability_days, difficulty: s.difficulty, lapses: s.lapses, review_count: s.review_count, next_review_at: s.next_review_at, last_review_at: s.last_review_at };
  saveProgress();
  state.queue = entry.order.slice();
  state.index = entry.index;
  state.flipped = true;
  state.dist[entry.grade] = Math.max(0, state.dist[entry.grade] - 1);
  state.answered = Math.max(0, state.answered - 1);
  state.firstPass = entry.beforeFirstPass;
  state.wrong = entry.beforeWrong.slice();
  renderStudy();
}

function diffParts(parent, child){
  var p = String(parent || ""), c = String(child || "");
  if (!p || c.indexOf(p) < 0) return [{ text: c, hit: false }];
  var at = c.indexOf(p), out = [];
  if (at > 0) out.push({ text: c.slice(0, at), hit: true });
  out.push({ text: p, hit: false, base: true });
  if (at + p.length < c.length) out.push({ text: c.slice(at + p.length), hit: true });
  return out;
}
function renderFamilies(){
  var host = document.getElementById("view-families"); if (!host) return;
  clear(host);
  var byId = {}; CARDS.forEach(function(c){ byId[c.id] = c; });
  var children = {}, roots = [];
  CARDS.forEach(function(c){
    if (c.parent_id && byId[c.parent_id] && c.parent_id !== c.id){ (children[c.parent_id] = children[c.parent_id] || []).push(c); }
    else roots.push(c);
  });
  var wrap = el("div", "families");
  roots.forEach(function(root){
    var kids = children[root.id] || [];
    var related = (root.related_ids || []).map(function(id){ return byId[id]; }).filter(Boolean);
    if (!kids.length && !related.length) {
      if (root.parent_id && byId[root.parent_id]) return;
    }
    var panel = el("div", "panel family");
    var head = el("div", "family-head");
    head.appendChild(el("div", "root", root.term));
    if (root.romaji) head.appendChild(el("div", "romaji", root.romaji));
    if (root.meaning) head.appendChild(el("div", "cm", root.meaning));
    var act = el("button", "btn act", "只复习这一族"); act.type = "button";
    act.addEventListener("click", function(){
      var ids = [root.id].concat(kids.map(function(k){ return k.id; }));
      state.queue = ids; state.index = 0; state.flipped = false; state.answered = 0; state.firstPass = 0; state.wrong = []; state.undo = []; state.dist = {1:0,2:0,3:0,4:0};
      setTab("study"); renderStudy();
    });
    head.appendChild(act);
    panel.appendChild(head);
    kids.forEach(function(kid){
      var row = el("div", "child");
      var term = el("span", "ct");
      diffParts(root.term, kid.term).forEach(function(part){ term.appendChild(el("span", part.hit ? "new" : "", part.text)); });
      row.appendChild(term);
      if (kid.romaji) row.appendChild(el("span", "romaji", kid.romaji));
      if (kid.meaning) row.appendChild(el("span", "cm", kid.meaning));
      panel.appendChild(row);
    });
    if (related.length){
      var rel = el("div", "related"); rel.appendChild(el("span", "", "↔ 横向关联"));
      related.forEach(function(r){
        var chip = el("button", "tag", r.term); chip.type = "button";
        chip.addEventListener("click", function(){ openCardInStudy(r.id); });
        rel.appendChild(chip);
      });
      panel.appendChild(rel);
    }
    wrap.appendChild(panel);
  });
  if (!wrap.firstChild) wrap.appendChild(el("div", "panel empty", "还没有成型的词族。导出前可在 KikuSub 里把母词与衍生词挂接起来。"));
  host.appendChild(wrap);
}
function openCardInStudy(id){
  state.queue = [id]; state.index = 0; state.flipped = false; state.answered = 0; state.firstPass = 0; state.wrong = []; state.undo = []; state.dist = {1:0,2:0,3:0,4:0};
  setTab("study"); renderStudy();
}

function renderBrowse(){
  var host = document.getElementById("browse-list"); if (!host) return;
  clear(host);
  var b = state.browse, needle = fold(b.q);
  var rows = CARDS.filter(function(card){
    if (b.film && cardFilms(card).indexOf(b.film) < 0) return false;
    if (b.tag && (card.tags || []).indexOf(b.tag) < 0) return false;
    if (b.mastery !== "" && ensureSrs(card).mastery !== Number(b.mastery)) return false;
    if (needle){
      var hay = [card.term, card.romaji, card.meaning, card.note].concat((card.examples || []).map(function(e){ return e.jp; })).join(" ");
      if (fold(hay).indexOf(needle) < 0) return false;
    }
    return true;
  });
  document.body.classList.toggle("mask-zh", b.mask === 1);
  document.body.classList.toggle("mask-jp", b.mask === 2);
  var maskBtn = document.getElementById("b-mask");
  if (maskBtn) maskBtn.textContent = b.mask === 0 ? "遮中文" : b.mask === 1 ? "遮日语" : "取消遮罩";
  var viewBtn = document.getElementById("b-view"); if (viewBtn) viewBtn.textContent = b.list ? "卡片" : "列表";
  if (!rows.length){ host.appendChild(el("div", "panel empty", "没有匹配的词卡。")); return; }
  var grid = el("div", b.list ? "list" : "grid");
  rows.forEach(function(card){
    var box = el("article", "panel lex-card"); box.setAttribute("data-id", card.id);
    box.appendChild(el("div", "t", card.term));
    if (card.romaji) box.appendChild(el("div", "r", card.romaji));
    box.appendChild(el("div", "m", card.meaning || "（待补释义）"));
    (card.examples || []).slice(0, 1).forEach(function(ex){ box.appendChild(el("div", "ex", ex.jp)); });
    var foot = el("div", "foot");
    var m = el("span", "mastery"); var mastery = ensureSrs(card).mastery;
    for (var i=0;i<3;i++){ m.appendChild(el("i", mastery > i ? "on" : "")); } foot.appendChild(m);
    if (card.encounters > 1) foot.appendChild(el("span", "", "×" + card.encounters));
    (card.tags || []).slice(0, 2).forEach(function(t){ foot.appendChild(el("span", "tag", t)); });
    box.appendChild(foot);
    box.addEventListener("click", function(){ if (b.mask){ box.classList.toggle("revealed"); } });
    grid.appendChild(box);
  });
  host.appendChild(grid);
}

function exportProgress(){
  var doc = progressDoc();
  var blob = new Blob([JSON.stringify(doc, null, 2)], { type: "application/json" });
  var url = URL.createObjectURL(blob);
  var a = document.createElement("a");
  a.href = url;
  a.download = "kikusub-review-progress-" + FP + ".json";
  document.body.appendChild(a); a.click(); document.body.removeChild(a);
  setTimeout(function(){ URL.revokeObjectURL(url); }, 1000);
}

function fillSelects(){
  var films = allFilms(), tags = allTags();
  ["f-film", "b-film"].forEach(function(id){
    var sel = document.getElementById(id); if (!sel) return;
    films.forEach(function(f){ var o = el("option", "", f); o.value = f; sel.appendChild(o); });
  });
  ["f-tag", "b-tag"].forEach(function(id){
    var sel = document.getElementById(id); if (!sel) return;
    tags.forEach(function(t){ var o = el("option", "", t); o.value = t; sel.appendChild(o); });
  });
}

function bind(){
  document.querySelectorAll("[data-tab]").forEach(function(btn){ btn.addEventListener("click", function(){ setTab(btn.getAttribute("data-tab")); }); });
  document.querySelectorAll("[data-theme-btn]").forEach(function(btn){ btn.addEventListener("click", function(){ applyTheme(btn.getAttribute("data-theme-btn")); }); });
  var exp = document.getElementById("export-progress"); if (exp) exp.addEventListener("click", exportProgress);
  var film = document.getElementById("f-film"); if (film) film.addEventListener("change", function(){ state.filter.film = film.value; buildQueue(); renderStudy(); });
  var tag = document.getElementById("f-tag"); if (tag) tag.addEventListener("change", function(){ state.filter.tag = tag.value; buildQueue(); renderStudy(); });
  var type = document.getElementById("f-type"); if (type) type.addEventListener("change", function(){ state.filter.type = type.value; state.flipped = false; renderStudy(); });
  var scope = document.getElementById("f-scope"); if (scope) scope.addEventListener("change", function(){ state.filter.scope = scope.value; buildQueue(); renderStudy(); });
  var bs = document.getElementById("b-search"); if (bs) bs.addEventListener("input", function(){ state.browse.q = bs.value; renderBrowse(); });
  var bf = document.getElementById("b-film"); if (bf) bf.addEventListener("change", function(){ state.browse.film = bf.value; renderBrowse(); });
  var bt = document.getElementById("b-tag"); if (bt) bt.addEventListener("change", function(){ state.browse.tag = bt.value; renderBrowse(); });
  var bm = document.getElementById("b-mastery"); if (bm) bm.addEventListener("change", function(){ state.browse.mastery = bm.value; renderBrowse(); });
  var maskBtn = document.getElementById("b-mask"); if (maskBtn) maskBtn.addEventListener("click", function(){ state.browse.mask = (state.browse.mask + 1) % 3; renderBrowse(); });
  var viewBtn = document.getElementById("b-view"); if (viewBtn) viewBtn.addEventListener("click", function(){ state.browse.list = !state.browse.list; renderBrowse(); });
  document.addEventListener("keydown", function(e){
    if (state.tab !== "study") return;
    var target = e.target || {}; if (target.tagName === "INPUT" || target.tagName === "SELECT" || target.tagName === "TEXTAREA") return;
    if (e.key === " " || e.key === "Spacebar"){ e.preventDefault(); if (currentCard() && !state.flipped){ state.flipped = true; renderStudy(); } return; }
    if (e.key === "z" || e.key === "Z"){ e.preventDefault(); undoGrade(); return; }
    if (e.key === "r" || e.key === "R"){ var c = currentCard(); if (c){ e.preventDefault(); playTerm(c); } return; }
    if (state.flipped && ["1","2","3","4"].indexOf(e.key) >= 0){ e.preventDefault(); grade(Number(e.key)); }
  });
}

function boot(){
  var pick = "washi";
  try { var savedTheme = localStorage.getItem(THEME_KEY); if (savedTheme) pick = savedTheme; } catch (e) {}
  if (["washi","midnight","studio"].indexOf(pick) < 0) pick = document.documentElement.getAttribute("data-theme") || "washi";
  applyTheme(pick);
  applyLocalProgress();
  var sub = document.getElementById("subtitle");
  if (sub) sub.textContent = CARDS.length + " 条词卡 · " + (Number(DATA.audio_count) || 0) + " 条原声 · 离线可用";
  fillSelects();
  bind();
  buildQueue();
  renderStudy();
  var savedEl = document.getElementById("stat-saved"); if (savedEl) savedEl.textContent = String(Object.keys(state.progress).length);
}
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot); else boot();
})();
</script>
</body>
</html>
"""


__all__ = [
    "HTML_THEMES", "DEFAULT_THEME", "AUDIO_SIZE_WARN_BYTES", "PROGRESS_FIELDS",
    "SYNC_KIND", "SYNC_VERSION", "build_package", "render_html", "anki_tsv",
]
