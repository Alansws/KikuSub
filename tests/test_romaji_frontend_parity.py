"""前后端同一套假名↔罗马音规则的**一致性守卫**（2026-12-09）。

背景：收录面板要「零延迟」地把 `ぐちゅぐちゅ` 补成 `guchuguchu`，所以渲染层必须有
一份本地转换（`lib/lexiconKana.ts`）；而落盘归一化只有后端一份
（`core/romaji_kana.py`，契约 §3.4.32）。**两份表一定会漂开**——除非有人盯着。

这条用例就是那个「盯着的人」：用同一批样例分别跑 Python 与 node，逐字比对。
任何一边改了表（加了外来音、换了促音写法）而另一边没跟上，这里立刻红。
前端算出来的值永远只是输入提示，保存时后端会再算一次——但两边给出的提示不一致
本身就是 bug（用户看到 `guchuguchu`，存进去变成 `guchu-guchu`）。

跑不了 node 的环境（轻量 CI）自动 skip，不阻塞 `pytest -q`。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from core import romaji_kana as rk

REPO_ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")

#: 覆盖全部转换分支：五十音 / 浊半浊 / 拗音 / 促音 / 长音 / 外来音 / ん 的撇号 / 片假名。
SAMPLES = [
    "ぐちゅぐちゅ", "ギンギン", "ぎんぎん", "しこしこ", "がっこう", "まっちゃ",
    "きょう", "しゃしん", "じゃない", "ちいさい", "ふぁん", "しんよう", "おんな",
    "らーめん", "コーヒー", "きもちよくしてあげる", "やばい", "あっ", "てぃー",
    "ゔぁいおりん", "きもち・よく", "テスト です",
]

ROMAJI_SAMPLES = [
    "gingin", "guchuguchu", "gakkou", "shikoshiko", "sugoi", "kyou", "janai",
    "tya", "onnna", "hantai",
]


def _node_eval(script: str) -> dict:
    proc = subprocess.run(
        [NODE, "--experimental-strip-types", "--input-type=module", "-e", script],
        cwd=REPO_ROOT / "desktop",
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr[-1500:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


@pytest.mark.skipif(NODE is None, reason="没有 node：跳过前后端一致性比对")
def test_kana_to_romaji_matches_frontend() -> None:
    script = (
        "import { kanaToRomaji, isKanaOnly, foldScript } from './renderer/src/lib/lexiconKana.ts';"
        f"const samples = {json.dumps(SAMPLES, ensure_ascii=False)};"
        "console.log(JSON.stringify(samples.map((s) => ({"
        "s, romaji: kanaToRomaji(s), kana_only: isKanaOnly(s), fold: foldScript(s) }))));"
    )
    rows = _node_eval(script)
    mismatched = []
    for row in rows:
        sample = row["s"]
        backend = rk.to_romaji(sample).text
        if row["romaji"] != backend:
            mismatched.append(f"{sample}: 前端 {row['romaji']!r} ≠ 后端 {backend!r}")
        if row["kana_only"] != rk.is_kana_only(sample):
            mismatched.append(f"{sample}: is_kana_only 不一致")
        if row["fold"] != rk.fold_script(sample):
            mismatched.append(f"{sample}: fold_script 不一致")
    assert mismatched == [], "前后端的假名↔罗马音规则漂开了：\n" + "\n".join(mismatched)


@pytest.mark.skipif(NODE is None, reason="没有 node：跳过前后端一致性比对")
def test_romaji_to_kana_matches_backend_where_frontend_claims_it() -> None:
    """前端认得的罗马音，后端必须切出同一个假名（前端更窄是有意的，反过来不行）。"""
    script = (
        "import { romajiToKana } from './renderer/src/lib/lexiconKana.ts';"
        f"const samples = {json.dumps(ROMAJI_SAMPLES)};"
        "console.log(JSON.stringify(samples.map((s) => ({ s, kana: romajiToKana(s) }))));"
    )
    mismatched = []
    for row in _node_eval(script):
        if not row["kana"]:
            continue
        backend = rk.to_kana(row["s"]).text
        if backend != row["kana"]:
            mismatched.append(f"{row['s']}: 前端 {row['kana']!r} ≠ 后端 {backend!r}")
    assert mismatched == [], "前后端的罗马音→假名规则漂开了：\n" + "\n".join(mismatched)
