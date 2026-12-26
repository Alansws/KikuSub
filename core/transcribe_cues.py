"""日语断句、幻觉检测、提示词门控与字幕后处理（零 torch/transformers）。

从 core/transcribe.py 纯搬运拆出（Package 4），所有阈值、正则与算法逐字节未改。
依赖方向严格单向：transcribe -> transcribe_cues -> transcribe_audio。
"""

from __future__ import annotations

import re

import numpy as np

from .subtitles import SubtitleCue
from .transcribe_audio import (
    CUT_SNAP_FRAME_MS,
    RETRY_MAX_CHARS_PER_S,
    RETRY_REPEAT_MIN_CHARS,
    SAMPLE_RATE,
    _energy_valley_cut,
)

# 空文本判定：模型遇到纯静音/配乐时很少返回空串，而是返回「…」「…。」「♪」这类占位符。
# 若只认 ""，这些段会被当成"有内容"写进字幕，却又被清理环节当空条目删掉，
# 结果是字幕出现空档、漏句清单却是空的。这里统一两边的口径。
BLANK_TEXT_RE = re.compile(r"^[\s\u3000…‥⋯。、，．.,!！?？\-ー~〜♪♬「」『』（）()\[\]【】]*$")

# 日语断句语言学资产：两条引擎共用（Whisper 分句兜底 / Qwen 断句 DP）
# ==============================================================================

SMALL_KANA = set("っッゃゅょャュョぁぃぅぇぉァィゥェォゎヮヵヶ")
PROLONGED_SOUNDS = set("ー〜～")
CENSOR_MARKS = set("○〇◯")
JAPANESE_PARTICLES = set("は が を に で へ と も から まで より ね よ わ か の".split())
HONORIFIC_PREFIXES = set("おご御")

# 禁切词：在这些词内部下刀等于把词劈开
FORBIDDEN_WORDS = (
    "これ", "それ", "あれ", "どれ",
    "なんか", "なんて", "なんで", "ちょっと",
    "やっぱり", "どうして", "だから", "だけど",
    "ありま", "ございま", "お願い",
    "あと", "けれども", "けれど", "なんです", "んです",
    "として", "ですから", "なので",
    "まして", "ました", "ません", "ったら", "ったり",
    "てまして", "てました", "ていた", "ている", "ていく", "てみる", "てた",
)


def _is_kana(ch: str) -> bool:
    return bool(ch) and ("\u3040" <= ch <= "\u30ff" or "\u31f0" <= ch <= "\u31ff")


def _is_kanji(ch: str) -> bool:
    return bool(ch) and ("\u4e00" <= ch <= "\u9fff" or "\u3400" <= ch <= "\u4dbf")


def forbidden_cut_positions(text: str) -> bytearray:
    """禁切表：返回长度 len(text)+1 的布尔数组，1 表示"在下标处下刀"禁止。

    覆盖两类硬禁则：**音节级**（小假名、长音符、片假名连写、汉字连写、ASCII 词内、
    敬语前缀、ま+す/せ/し、こそ+う）与**词级**（FORBIDDEN_WORDS 内部）。
    只判"能不能切"，不判"该不该切"——助词后/汉字转假名这类偏好仍由调用方决定。

    实现要点：词级禁则一次扫描全文本标进数组（O(n·W)），而不是对每个候选切点
    重扫一遍（O(n·W·n)）。`_break_costs` 与 Whisper 的超长兜底共用这一份结果。
    """
    n = len(text)
    blocked = bytearray(n + 1)
    if n < 2:
        return blocked

    for p in range(1, n):
        prev_ch, next_ch = text[p - 1], text[p]
        if (
            next_ch in SMALL_KANA
            or prev_ch in SMALL_KANA
            or next_ch in PROLONGED_SOUNDS
            or prev_ch in PROLONGED_SOUNDS
            or (prev_ch.isascii() and prev_ch.isalnum() and next_ch.isascii() and next_ch.isalnum())
            or ("\u30a0" <= prev_ch <= "\u30ff" and "\u30a0" <= next_ch <= "\u30ff")
            or (_is_kanji(prev_ch) and _is_kanji(next_ch))
            or (prev_ch in HONORIFIC_PREFIXES and _is_kanji(next_ch))
            or (prev_ch in CENSOR_MARKS and (_is_kana(next_ch) or _is_kanji(next_ch) or next_ch in CENSOR_MARKS))
            or (next_ch in CENSOR_MARKS and (_is_kana(prev_ch) or _is_kanji(prev_ch)))
            or (prev_ch == "ま" and next_ch in ("す", "せ", "し"))
            or (prev_ch in "こそことのほもろよごぞどぼぽ" and next_ch == "う")
        ):
            blocked[p] = 1

    for word in FORBIDDEN_WORDS:
        start = 0
        while (idx := text.find(word, start)) != -1:
            # 词内部（首字之后、末字之前）的每个位置都禁止下刀
            blocked[idx + 1 : idx + len(word)] = b"\x01" * (len(word) - 1)
            start = idx + 1
    return blocked


_HARD_SPLIT_PUNCT = set("、。！？!?…‥，,・：:；;")
_HARD_SPLIT_PARTICLES = set("はがをにでへともねよわかの")
# 超长单句在「助词后」断句的候选助词（用户口径：は が を に で と て）。
# 含 へ/も/の/や 是同一类「格助词/系助词后」的延伸，切出来同样是完整短语。
_CUE_SPLIT_PARTICLES = set("はがをにでとてへものや")


def _hard_split_text(text: str, max_chars: int, lookback_ratio: float = 0.34) -> list[str]:
    """超长单行的兜底切分：从目标点向前找最近的**自然**切点。

    优先级：标点后 > 助词后 > 窗口内任何未被禁则挡住的位置 > 按 max_chars 硬切。
    标点/助词在更宽的窗口里找（宁可切短一点换一个自然边界），都没有才退回窄窗口
    取最近合法点。宁可切得短一点，也不在词中间下刀，更不让一条字幕超出宽度上限。
    """
    max_chars = max(1, int(max_chars))
    text = text or ""
    n = len(text)
    if n <= max_chars:
        return [text] if text else []

    blocked = forbidden_cut_positions(text)
    narrow = max(2, int(max_chars * lookback_ratio))
    wide = max(narrow + 1, int(max_chars * 0.5))
    out: list[str] = []
    start = 0
    while start < n:
        if n - start <= max_chars:
            out.append(text[start:])
            break
        target = start + max_chars

        cut = 0
        particle_cut = 0
        for p in range(target, max(start + 1, target - wide) - 1, -1):
            if blocked[p]:
                continue
            if text[p - 1] in _HARD_SPLIT_PUNCT:
                cut = p
                break
            if not particle_cut and text[p - 1] in _HARD_SPLIT_PARTICLES:
                particle_cut = p
        if not cut:
            cut = particle_cut
        if not cut:
            for p in range(target, max(start + 1, target - narrow) - 1, -1):
                if not blocked[p]:
                    cut = p
                    break
        if cut <= start:
            cut = target
        out.append(text[start:cut])
        start = cut
    return out

JP_SENTENCE_SPLIT_RE = re.compile(r"([^。！？!?…\n]+[。！？!?…\n]+)")
JP_COMMA_SPLIT_RE = re.compile(r"([^、,]+[、,]+)")
REPEATED_CHUNK_RE = re.compile(r"(.{1,4}?)\1{5,}")


def _is_blank(text: str) -> bool:
    """是否为"无内容"：空串，或仅由空白/标点/省略号/音符组成。

    模型对纯静音与配乐段通常返回 "…" 而不是 ""，必须按同一口径判空，
    否则这类段既不重试、也不进漏句清单，却会在清理字幕时被删掉。
    """
    return bool(BLANK_TEXT_RE.match(text or ""))

#: `use_prev_text_prompt` 的静音闸门：上一句收尾到本句开头超过这么多秒就当作
#: 换场/长停顿，不再把上一句的语义当上下文带过来。ASMR 长片里翻页、换角色、走动
#: 都会造出 3s 以上的空白，这时上一句和本句通常不是同一段对话。
PROMPT_MAX_GAP_S = 3.0
#: 送进 `get_prompt_ids` 的上下文最多这么多字：Whisper 的提示段上限 224 token，
#: 日文字符基本 1 字 1 token，留出 <|startofprev|> 等特殊符的余量。
PROMPT_MAX_CHARS = 160
#: 装饰符号不发音。留在上下文里只会被模型照抄，把 `♡` `♪` 传染给下一条字幕
#: （D2 实测出现过 `だーてん→0点`、`♡` 顺着提示串到别的句尾）。
_PROMPT_DECOR_RE = re.compile("[♡♥♪♫♬☆★✧✿❀※]+")


def prompt_text_for(
    text: str,
    *,
    gap_s: float | None = None,
    suspicious: bool = False,
) -> str:
    """把「上一句已定稿字幕」裁成可安全送进 `prompt_ids` 的上下文。

    返回空串表示这一句不该当上下文。四道闸门，都是 D2 那轮实测踩出来的：

    - ``suspicious``：上一句刚被幻觉门控判为可疑（保留待复核），把它的文本
      当上下文等于把幻觉坐实成下一句的提示，宁可不传；
    - ``gap_s > PROMPT_MAX_GAP_S``：中间隔了长停顿，多半已经换场景/换人；
    - 去掉装饰符号后为空（「……」「♪♡」这类纯装饰）：没有语义可补；
    - 病理性复读（与幻觉门控同一条 :data:`REPEATED_CHUNK_RE`）：把复读当提示
      会让下一句也复读。
    """
    if suspicious:
        return ""
    if gap_s is not None and gap_s > PROMPT_MAX_GAP_S:
        return ""
    compact = _PROMPT_DECOR_RE.sub("", str(text or ""))
    compact = re.sub(r"\s+", " ", compact).strip()
    # 没有字母/数字（「♪♡…」「……♪」）就只是装饰，不当上下文。
    if not re.search(r"[^\W_]", compact) or REPEATED_CHUNK_RE.search(compact):
        return ""
    return compact[-PROMPT_MAX_CHARS:]


def start_repair_enabled(enable_start_repair: bool, used_backend: str) -> bool:
    """`whisper.enable_start_repair` 按实际切分器门控：仅 Silero 生效。

    2026-12 实测（W1 vs W6，139 条字幕）WhisperSeg 下句首拉回变动数为 0，
    仅白算全片 RMS；因此非 Silero 后端直接跳过，面板按 `backend_only="silero"` 同步置灰。
    """
    return bool(enable_start_repair) and str(used_backend or "") == "silero"


def prev_text_prompt_enabled(use_prev_text_prompt: bool, used_backend: str) -> bool:
    """`use_prev_text_prompt` 按**实际使用的切分器**门控：只在 Silero 上生效。

    同一条 320s 耳语素材、同一份 355 字参考、**同一个进程**里四格对照
    （见 `docs/contracts/params-and-presets.md` §8.1）：

    - Silero 0.25：CER 15.49% → **11.55%**（打开提示；修完 `reset_states()` 后两次重跑一致）；
    - WhisperSeg 0.45：CER 12.11% → **26.76%**（打开提示，反而更差）。

    WhisperSeg 的段更短，上一句文本很容易被整段复述进下一段，所以按后端门控；
    参数面板用 `backend_only` 按同一口径置灰，但**真正的门在这里**——只置灰不改行为
    等于欺骗（见 §9）。
    """
    return bool(use_prev_text_prompt) and str(used_backend or "") == "silero"


def _retry_suspicious(text: str, dur_s: float, prev_text: str) -> bool:
    """重试结果的可信度安全阀：语速超限或与上一段完全复读即判为不可信。"""
    compact = re.sub(r"\s+", "", text or "")
    if not compact:
        return False
    if dur_s > 0 and len(compact) / dur_s > RETRY_MAX_CHARS_PER_S:
        return True
    prev_compact = re.sub(r"\s+", "", prev_text or "")
    return len(compact) > RETRY_REPEAT_MIN_CHARS and compact == prev_compact


# 幻觉复核的命中原由（报告里显示为中文标签，见 app.HALLUCINATION_RULE_LABELS）
HALLUCINATION_REPEAT = "repeat"
HALLUCINATION_SHORT = "short"
HALLUCINATION_LOW_DENSITY = "low-density"


def hallucination_risk_reason(text: str, dur_s: float) -> str:
    """判断一段解码结果是否值得用“带时间戳”模式复核，返回命中的判据。

    返回空串表示不触发复核；否则返回下面三取一：

    - ``repeat``：病理性复读（去标点后同一 1–4 字单元连续 >=6 次）；
    - ``short``：时长 <1.2s 且至少 2 字——正常短句（「はい」）在时间戳模式下
      会保留，噪声/音乐段通常被解成「…」；
    - ``low-density``：时长 >=2s 却只有 <0.8 字/秒（8 秒只出 3 字），大概率非对白段。

    这里只判“要不要复核”，不判“是不是幻觉”——是否丢弃由时间戳复核决定。
    """
    compact = re.sub(r"\s+", "", text or "")
    if not compact:
        return ""
    # 复读常带标点（「じゅるっ、じゅるっ、…」），先去掉标点再匹配连续单元。
    repeat_probe = re.sub(r"[\s、。．，,\.!?！？…‥・〜]+", "", text or "")
    if REPEATED_CHUNK_RE.search(repeat_probe):
        return HALLUCINATION_REPEAT
    # 短段（<0.8s）无论字数多少都复核：正常短句在时间戳模式下会保留，
    # 噪声/音乐段通常解成「…」。门槛不能放到 1.2s——「いいよー」这种 1.0s 的
    # 正常短句会被时间戳复核判空而整条丢掉（2026-11-13 实测踩到）。
    if dur_s < 0.8 and len(compact) >= 2:
        return HALLUCINATION_SHORT
    # 长段却只吐出极少量字（「…信じる」3 字 / 8 秒）：大概率是非对白段。
    if dur_s >= 2.0 and len(compact) / dur_s < 0.8:
        return HALLUCINATION_LOW_DENSITY
    return ""


def hallucination_risk(text: str, dur_s: float, chunk: np.ndarray | None = None) -> bool:
    """兼容旧调用：只要命中任一复核判据就返回 True（``chunk`` 已不再参与判断）。"""
    return bool(hallucination_risk_reason(text, dur_s))


def sanitize_pathological_repeats(text: str) -> str:
    def _repl(match):
        unit = match.group(1)
        return unit * 3 + "…"

    prev = None
    curr = text
    while prev != curr:
        prev = curr
        curr = REPEATED_CHUNK_RE.sub(_repl, curr)
    return curr


def nearest_text_cut(text: str, target: int) -> int:
    """在文本里挑一个最接近 `target` 的**自然**切点（返回切点下标，0 表示找不到）。

    三档优先级，同档内取离 target 最近的那个：
    1. 标点后（、。！？…）——最自然；
    2. 助词后（は が を に で と て へ も の や）——用户指定的兜底口径；
    3. 任何未被禁则挡住的位置。

    禁则（`forbidden_cut_positions`）一律不破：小假名、长音符、汉字连写、词内等位置
    永远不选，宁可不切也不把词劈开。
    """
    n = len(text)
    if n < 4:
        return 0
    blocked = forbidden_cut_positions(text)
    punct: list[int] = []
    particle: list[int] = []
    anypos: list[int] = []
    for p in range(2, n - 1):  # 两侧都至少留 2 字，避免切出「は」「を」这种碎片
        if blocked[p]:
            continue
        anypos.append(p)
        prev_ch = text[p - 1]
        if prev_ch in _HARD_SPLIT_PUNCT:
            punct.append(p)
        elif prev_ch in _CUE_SPLIT_PARTICLES:
            particle.append(p)
    for tier in (punct, particle, anypos):
        if tier:
            return min(tier, key=lambda p: (abs(p - target), p))
    return 0


def _split_overlong_single(
    text: str,
    t0: float,
    t1: float,
    max_cue_dur: float,
    *,
    audio: np.ndarray | None = None,
    sample_rate: int = SAMPLE_RATE,
    char_times: list[tuple[float, float]] | None = None,
    depth: int = 0,
) -> list[tuple[float, float, str]]:
    """把「只有一句、但时长超过 max_cue_dur」的段拆成多条，返回 (start, end, text)。

    关键约束（用户口径）：**不允许脱离文本按时间对半硬切**。切点先从文本里选
    （标点后 > 助词后 > 合法位置，见 `nearest_text_cut`），时间再跟着文本走：

    1. 有字级/词级时间戳（Qwen CTC 路径）→ 直接用该字的时间边界；
    2. 没有时间戳但有音频（Whisper 路径）→ 按字符比例定位，再吸附到 ±0.35s 内的
       发音能量谷（`_energy_valley_cut`）；
    3. 两者都没有 → 纯按字符比例分配（仍然不是时间对半）。

    任一侧剩余时长不足 0.45s、或文本里找不到合法切点，就**不切**——宁可留一条
    超长字幕，也不制造半秒碎片或劈开词。
    """
    dur = t1 - t0
    if dur <= max_cue_dur or len(text) < 4 or depth >= 4:
        return [(t0, t1, text)]

    n = len(text)
    cut = nearest_text_cut(text, int(round(n / 2)))
    if cut <= 0:
        return [(t0, t1, text)]


    head, tail = text[:cut], text[cut:]

    if char_times is not None and len(char_times) >= n:
        cut_t = t0 + float(char_times[cut - 1][1])
    else:
        cut_t = t0 + dur * (cut / n)
        if audio is not None and audio.size:
            frame = max(1, int(sample_rate * CUT_SNAP_FRAME_MS / 1000))
            centre = int((cut_t - t0) * sample_rate)
            # 搜索窗 ±0.60s：语速与标点停顿的偏差通常在这个量级内；
            # 窗太窄（±0.35s）会漏掉真正的停顿，退化成按字符比例硬分。
            lo = max(0, centre - int(0.60 * sample_rate))
            hi = min(int(audio.size), centre + int(0.60 * sample_rate))
            if hi - lo >= 3 * frame:
                valley = _energy_valley_cut(audio, lo, hi, frame)
                # 返回 hi 表示窗口内没有显著能量谷（连续说话），保留按字符比例的位置
                if valley != hi:
                    cut_t = t0 + valley / sample_rate

    if cut_t - t0 < 0.45 or t1 - cut_t < 0.45:
        return [(t0, t1, text)]

    return _split_overlong_single(
        head, t0, cut_t, max_cue_dur,
        audio=audio, sample_rate=sample_rate, char_times=char_times, depth=depth + 1,
    ) + _split_overlong_single(
        tail, cut_t, t1, max_cue_dur,
        audio=audio, sample_rate=sample_rate, char_times=char_times, depth=depth + 1,
    )


def _cap_cue_durations(
    cues: list[SubtitleCue],
    max_cue_dur: float,
    *,
    audio: np.ndarray | None = None,
    sample_rate: int = SAMPLE_RATE,
    char_times: list[tuple[float, float]] | None = None,
) -> list[SubtitleCue]:
    """把仍超过 `max_cue_dur` 的字幕条再拆一刀（文本切点驱动，不按时间对半）。"""
    out: list[SubtitleCue] = []
    for cue in cues:
        if cue.end - cue.start > max_cue_dur:
            pieces = _split_overlong_single(
                cue.text, cue.start, cue.end, max_cue_dur,
                audio=audio, sample_rate=sample_rate, char_times=char_times,
            )
            out.extend(
                SubtitleCue(start=round(a, 3), end=round(b, 3), text=t) for a, b, t in pieces
            )
        else:
            out.append(cue)
    return out


def split_text_into_cues(
    text: str,
    seg_start: float,
    seg_end: float,
    max_cue_dur: float = 4.2,
    max_cue_chars: int = 20,
    *,
    audio: np.ndarray | None = None,
    sample_rate: int = SAMPLE_RATE,
    char_times: list[tuple[float, float]] | None = None,
) -> list[SubtitleCue]:
    clean_text = sanitize_pathological_repeats(text.strip())
    seg_dur = max(0.05, seg_end - seg_start)

    if seg_dur <= max_cue_dur and len(clean_text) <= max_cue_chars:
        return [SubtitleCue(start=round(seg_start, 3), end=round(seg_end, 3), text=clean_text)]

    parts = [p.strip() for p in JP_SENTENCE_SPLIT_RE.split(clean_text) if p.strip()]
    if not parts:
        parts = [clean_text]

    refined_parts: list[str] = []
    for p in parts:
        if len(p) > max_cue_chars:
            sub = [s.strip() for s in JP_COMMA_SPLIT_RE.split(p) if s.strip()]
            if not sub:
                sub = [p]
            for piece in sub:
                # 逗号再切后仍超宽的片段（无标点长句 / 一口气说完的台词）走禁则兜底，
                # 否则这一条会以超长单行的形式直接进成品。
                if len(piece) > max_cue_chars:
                    refined_parts.extend(_hard_split_text(piece, max_cue_chars))
                else:
                    refined_parts.append(piece)
        else:
            refined_parts.append(p)

    if not refined_parts:
        return [SubtitleCue(start=round(seg_start, 3), end=round(seg_end, 3), text=clean_text)]

    num_parts = len(refined_parts)
    if num_parts == 1:
        # 单句：先按整段返回，超长部分统一交给末尾的 _cap_cue_durations 处理
        # （旧行为是直接返回、忽略 max_cue_dur，实测最长 6.10s、10 条 >4.3s）。
        cues = [SubtitleCue(start=round(seg_start, 3), end=round(seg_end, 3), text=refined_parts[0])]
        return _cap_cue_durations(cues, max_cue_dur, audio=audio, sample_rate=sample_rate,
                                  char_times=char_times)

    weights: list[float] = []
    for p in refined_parts:
        w = 3.0 + min(float(len(p)), max_cue_chars * 1.8)
        weights.append(w)

    total_weight = sum(weights)
    raw_durs = [seg_dur * (w / total_weight) for w in weights]

    min_guard = min(seg_dur / num_parts, 0.45)
    allocated_durs: list[float] = []
    for d in raw_durs:
        allocated_durs.append(max(d, min_guard))

    sum_alloc = sum(allocated_durs)
    if sum_alloc > 0:
        scaled_durs = [seg_dur * (d / sum_alloc) for d in allocated_durs]
    else:
        scaled_durs = [seg_dur / num_parts] * num_parts

    cues = []
    curr_t = seg_start
    for i, p in enumerate(refined_parts):
        end_t = seg_end if i == num_parts - 1 else curr_t + scaled_durs[i]
        cues.append(
            SubtitleCue(
                start=round(max(0.0, curr_t), 3),
                end=round(end_t, 3),
                text=p,
            )
        )
        curr_t = end_t

    # 权重分配只看字数，遇到「一句很长 + 一句很短」的段，长的那条仍可能超上限
    # （实测主题歌区间出现过两条连续 5.00s）。这里统一再兜一刀。
    return _cap_cue_durations(cues, max_cue_dur, audio=audio, sample_rate=sample_rate,
                              char_times=None)


_TERMINAL_PUNCT = set("。！？!?…")


def merge_fragmented_cues(
    cues: list[SubtitleCue],
    *,
    max_gap_s: float = 0.08,
    max_cue_chars: int = 20,
    max_cue_dur: float = 4.2,
) -> list[SubtitleCue]:
    """把被 VAD 从句子中间切断的相邻残句并回一条。

    分窗 VAD 的代价是会在长音的停顿处切得比整段检测更碎：「いつも見たそうに」+
    「してたもんねー」原本是一句话。这里只并**看起来就是半句**的组合：

    * 两条几乎贴着（间隔 <= max_gap_s），上一句**没有**以句末标点/省略号收尾；
    * 合并后不超过单条字数与时长上限（不放开上限：一旦为了合并把字幕撑到 4.8s，
      在核对台里就成了「超长条」，得不偿失）。

    以「…」结尾一律不并——那是用户明确断开的地方（「出ちゃうね…」/「出ちゃう出ちゃう…」）。
    """
    merged: list[SubtitleCue] = []
    for cue in cues:
        if merged:
            prev = merged[-1]
            gap = cue.start - prev.end
            tail = prev.text.rstrip()
            combined = prev.text + cue.text
            if (
                -0.02 <= gap <= max_gap_s
                and tail
                and tail[-1] not in _TERMINAL_PUNCT
                and len(combined) <= max_cue_chars
                # 合并后的上限必须就是 max_cue_dur：旧的 +0.6 容差会让
                # split_text_into_cues 刚切到 4.2s 的两段又并成 4.4–4.8s 超长条。
                and cue.end - prev.start <= max_cue_dur
            ):
                merged[-1] = SubtitleCue(start=prev.start, end=cue.end, text=combined)
                continue
        merged.append(cue)
    return merged


def apply_cue_padding(
    cues: list[SubtitleCue],
    pad_s: float,
    duration_s: float | None = None,
) -> list[SubtitleCue]:
    if pad_s <= 0 or not cues:
        return cues
    limit = duration_s if duration_s is not None else max(c.end for c in cues) + pad_s
    padded: list[SubtitleCue] = []
    for i, cue in enumerate(cues):
        start = max(0.0, cue.start - pad_s)
        if i:
            start = max(start, padded[-1].end)
        end = cue.end + pad_s
        if i + 1 < len(cues):
            end = min(end, cues[i + 1].start)
        end = min(float(limit), end)
        if end <= start:
            start, end = cue.start, max(cue.end, cue.start + 0.001)
        padded.append(SubtitleCue(start=start, end=end, text=cue.text))
    return padded
