"""单句 AI 判定（两版引擎转写 → 第三版建议，也支持无识别时按线索还原）。

这条车道刻意**不是提案**：

- 没有 digest、没有提案文件、不经过 ``apply_polish()``；
- 只把这一句的材料（A/B 文本、可选听音线索、最近几轮追问）与前后各 3 句上下文
  发给模型；
- 不发送时间轴、音频或界面截图；
- 结果只是检查器里的第三张卡，采用时走既有 ``updateCue()``（一步历史）。

材料组合决定提示词：双版对照 / 单版纠偏 / 无识别（只能靠上下文 + 听音线索还原）/
多轮追问。本地 2048 context 是硬约束：``hint`` 与最近 6 轮都有上限，同时按总字符
预算从最旧的记录开始裁，绝不把超长 prompt 塞给模型。

模型输出按语言分开提示：日语素材不要被中文校对规则改写，中文素材也不要被
日语语法（助词/活用）带偏。解析失败只允许上层重问一次，绝不产出半份结果。

**听音线索 = 空耳任务**（2026-12-09 用户报障）：线索多半是拉丁罗马音或中文谐音，
描述的是**读音**而不是成品文本。旧提示词只说「线索只用来定位发音，不要照抄线索里的
中文」，既没定义「该转成什么表记」，也没有任何输出闸门，结果模型直接把
``Hola, Kong Na Ji Su Lu No`` 当答案交出来、用户采纳后污染 A 版，下一轮又因为
「以已识别版本为骨架」而越发改不动。现在这条车道明确要求：线索 → 日语表记，
并用 ``core/romaji_kana`` 给出确定性候选、用 ``parse_result`` 的文字系统闸门兜底。
"""

from __future__ import annotations

import re

from .romaji_kana import candidate_line, is_latin_hint

MAX_CONTEXT_CUES = 3
MAX_TEXT_CHARS = 300
MAX_NOTE_CHARS = 120
MAX_CONTEXT_CHARS = 200

# 追问材料的上限；真正的约束见 ``MAX_USER_CHARS``（本地 2048 context）。
MAX_HINT_CHARS = 400
MAX_HISTORY_ROUNDS = 6
MAX_HISTORY_MESSAGE_CHARS = 260
MAX_HISTORY_CHARS = 400
MAX_CONTEXT_TOTAL_CHARS = 450
# 整个 user 消息（含标题、分隔）的字符预算。system 约 400 字，输出 JSON 约 100 字；
# 1300 + 444 + 100 仍留在 2048 context 内，且给中日文的分词差异留了余量。
MAX_USER_CHARS = 1300

_WS_RE = re.compile(r"\s+")
_SRT_TIME_RE = re.compile(r"\d{1,2}:\d{2}:\d{2}(?:[,.]\d{1,3})?|\d{1,2}:\d{2}[,.]\d{3}")
_ARROW_RE = re.compile(r"-->")

Message = dict[str, str]


class ArbitrationError(ValueError):
    """模型输出不能当作一句字幕使用。"""


def normalize_lang(lang: str) -> str:
    """把引擎语种收成提示词分支；未知语种走通用模板。

    只按 ``ja`` / ``zh`` 前缀判断是不够的：引擎注册表把语种写成展示名
    （``languages=("日语",)``），前端曾把这个展示名原样当 ``lang`` 发过来，于是
    核对台的单句判定一直落到通用模板（`/no_think` 语种约束全丢）。这里同时认
    中日文明写；``generic`` 只留给真正未知的语种。
    """
    value = str(lang or "").strip().lower()
    if value.startswith("ja") or value.startswith("日语"):
        return "ja"
    if value.startswith("zh") or value.startswith("中文") or value.startswith("汉语"):
        return "zh"
    return "generic"


def _clean_text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return _WS_RE.sub(" ", value).strip()


def _clean_context(items: object, *, keep_nearest: bool) -> list[str]:
    """清洗上下文并只保留离当前句最近的 3 条。

    ``keep_nearest=True`` 用于前文（调用方可能多传了几条，保留末尾 3 条）；
    后文保留开头 3 条。空字符串直接丢弃——ASR 漏识别的空白句不该占上下文预算。
    """
    if not isinstance(items, (list, tuple)):
        return []
    cleaned = [_clean_text(item) for item in items]
    cleaned = [text[:MAX_CONTEXT_CHARS] for text in cleaned if text]
    return cleaned[-MAX_CONTEXT_CUES:] if keep_nearest else cleaned[:MAX_CONTEXT_CUES]


def _item_field(item: object, name: str) -> object:
    if isinstance(item, dict):
        return item.get(name)
    return getattr(item, name, None)


def _history_chars(messages: list[Message]) -> int:
    # 标签（「用户：」/「AI：」）与换行也占预算，按每条 4 字估算。
    return sum(len(item["text"]) + 4 for item in messages)


def _clean_history(items: object) -> list[Message]:
    """把追问记录收成 ``[{role, text}]``：最多 6 轮、单条有上限，保留最近的尾部。"""
    if not isinstance(items, (list, tuple)):
        return []
    messages: list[Message] = []
    for item in items:
        role = str(_item_field(item, "role") or "").strip().lower()
        if role not in ("user", "assistant"):
            continue
        text = _clean_text(_item_field(item, "text"))[:MAX_HISTORY_MESSAGE_CHARS]
        if text:
            messages.append({"role": role, "text": text})
    # 先限轮次（一轮 = 用户 + AI 两条），畸形输入多留几条，后面再整理。
    # 不强行丢掉开头的 AI 消息：首轮判定可能没有用户线索，那条 AI 结论仍是
    # 后续追问的重要上下文。
    return messages[-MAX_HISTORY_ROUNDS * 2 :]


def _fit_history(messages: list[Message], budget: int) -> list[Message]:
    """按字符预算裁剪：从最旧的一条开始丢，仍超才截断最旧的一条。"""
    if budget <= 0:
        return []
    kept = [dict(item) for item in messages]
    # 从最旧的一条开始丢，保留最近的连续对话；开头落在 AI 行也允许。
    while kept and _history_chars(kept) > budget:
        kept.pop(0)
    if kept and _history_chars(kept) > budget:
        overflow = _history_chars(kept) - budget
        first = kept[0]
        keep = max(0, len(first["text"]) - overflow)
        first["text"] = first["text"][:keep].rstrip()
        if not first["text"]:
            kept.pop(0)
    return kept


def _context_within(
    before: object, after: object, budget: int
) -> tuple[list[str], list[str]]:
    """在字符预算内取上下文，前后交替、由近及远；放不下的条目截断或丢弃。"""
    before_texts = _clean_context(before, keep_nearest=True)
    after_texts = _clean_context(after, keep_nearest=False)
    before_keep: list[str] = []
    after_keep: list[str] = []
    remaining = max(0, budget)
    step = 0
    while step < max(len(before_texts), len(after_texts)):
        if step < len(after_texts):
            text = after_texts[step]
            cost = len(text) + 1
            if cost <= remaining:
                after_keep.append(text)
                remaining -= cost
            elif remaining >= 8:
                after_keep.append(text[: remaining - 1].rstrip())
                remaining = 0
                break
            else:
                break
        if step < len(before_texts):
            text = before_texts[-1 - step]
            cost = len(text) + 1
            if cost <= remaining:
                before_keep.append(text)
                remaining -= cost
            elif remaining >= 8:
                before_keep.append(text[: remaining - 1].rstrip())
                remaining = 0
                break
            else:
                break
        step += 1
    before_keep.reverse()
    return before_keep, after_keep


def _materials_mode(text_a: str, text_b: str) -> str:
    if text_a and text_b:
        return "same" if text_a == text_b else "dual"
    if text_a or text_b:
        return "single"
    return "blind"


def _classify_hint(clue: str) -> str:
    if not clue:
        return "none"
    if is_latin_hint(clue):
        return "romaji"
    return "mixed"


def _system_prompt(
    lang: str,
    *,
    mode: str,
    has_hint: bool,
    has_history: bool,
    hint_kind: str = "none",
    candidate: str = "",
    ab_is_foreign: bool = False,
    note_first: bool = False,
) -> str:
    """按语种与材料组合组织 system prompt；输出契约始终是同一份 JSON。

    ``hint_kind`` 区分纯罗马音（``romaji``）、混合线索（``mixed``）与无线索（``none``）；
    ``ab_is_foreign`` 表示 A/B 本身已经不是日语表记（多半是上一轮被拉丁串污染）。
    有用户线索或 A/B 被污染时都要放开「只许在原文本上小改」的约束——否则正确还原
    相对原稿就是「整句重写」，模型会被自己的规则拦住。
    """
    if lang == "ja":
        base = (
            "你是日语字幕校对员。用户正在核对一段日语音频，ASR 引擎没有完整听清，"
            "需要你还原这一句里最可能的日语。"
        )
        rules = """注意：
- ASR 常见错误是同音词、助词、长音/促音、断词和口语省略；
- 不要因为某一版更通顺就选它，以日语口语的实际发音和上下文为准；
- 不要按中文语序重写，也不要翻译成中文。"""
        target = "日语"
        script_rule = (
            "- 输出必须是日语表记（平假名 / 片假名 / 汉字混写）；"
            "**严禁**输出罗马音、拉丁字母或英文，**严禁**输出中文。"
        )
    elif lang == "zh":
        base = (
            "你是中文字幕校对员。用户正在核对一段中文音频，ASR 引擎没有完整听清，"
            "需要你还原这一句里最可能的中文。"
        )
        rules = """注意：
- ASR 常见错误是同音字、前后鼻音、儿化、断词、语气词和口语省略；
- 不要按日语语法或日语语序改中文，也不要把口语改写成书面语；
- 以中文口语的实际发音和上下文为准。"""
        target = "中文"
        script_rule = "- 输出必须是简体中文；不要输出拼音、拉丁字母或日语假名。"
    else:
        base = (
            "你是字幕校对员。用户正在核对一段音频，ASR 引擎没有完整听清，"
            "需要你还原这一句里最可能的文本。"
        )
        rules = """注意：
- ASR 常见错误是同音词、断词、口语省略和发音相近的词；
- 以实际发音和上下文为准，不要为了通顺补写没有依据的内容。"""
        target = "与材料相同语言"
        script_rule = "- 输出的表记必须与前后文一致；不要把读音线索原样当作字幕文本。"

    mode_line = {
        "dual": "两个 ASR 引擎给出了 A 和 B 两个不一致的版本。",
        "same": "两个 ASR 引擎给出了一致的文本；用户仍想请你复核这一句。",
        "single": "只有一个 ASR 引擎识别出了文本，另一版为空；请结合上下文补齐或纠错。",
        "blind": "两个 ASR 引擎都没有识别到内容；只能根据上下文和用户提供的线索还原。",
    }[mode]

    dual_same_sound_guard = (
        "若 A 与 B 读音基本一致（仅假名写法、长音或标点不同），只许择一写法，"
        "严禁脱离 A/B 原读音改写成其他词句；在 A 与 B 二选一时，优先尊重实际语音特征，"
        "不得凭前文惯性编造 A/B 均未出现的句子。"
        if lang == "ja"
        else (
            "若 A 与 B 读音基本一致（仅写法或标点不同），只许择一写法，"
            "严禁脱离 A/B 原读音改写成其他词句；在 A 与 B 二选一时，优先尊重实际语音特征，"
            "不得凭前文惯性编造 A/B 均未出现的句子。"
        )
    )
    # A/B 已经是拉丁串等非日语表记时，这条「只许择一写法」的护栏会反过来锁死正确行为：
    # 正确还原相对污染文本必然是整句重写。此时让位给「线索优先」。
    if ab_is_foreign:
        dual_same_sound_guard = (
            "A/B 里出现的是罗马音或拉丁串，不是可用的日语表记；"
            "此时以听音线索为准整句还原成日语，不受「只许择一写法」限制。"
        )

    if has_hint:
        mode_guard = (
            "用户主动提供了听音或语义线索；原 ASR 识别的 A/B 稿很可能是严重幻听或完全不可用。"
            "若用户线索与 A/B 冲突，必须以用户线索和前后文为准，允许整句推翻重写，"
            "不受‘以已识别版本为骨架’或‘只许择一写法’的限制。"
        )
    else:
        mode_guard = {
            "dual": f"两版各有对错时可以合并成一句最自然的{{target}}；{dual_same_sound_guard}",
            "same": "两版一致时优先保留原文；只有上下文或线索明确指向另一句时才改。",
            "single": (
                "以已识别到的一版为骨架，只改有明显发音依据的错误，不要整句重写成无关内容。"
                if not ab_is_foreign
                else "已识别到的一版不是日语表记（罗马音 / 拉丁串），"
                "不要以它为骨架；请根据听音线索与上下文整句还原成日语。"
            ),
            "blind": "线索与上下文不足时，给出最可能的还原，并在 note 里写明不确定。",
        }[mode].format(target=target)

    guidance: list[str] = []
    if hint_kind == "romaji" and lang == "ja":
        # 这是「空耳 → 日语表记」这条任务的定义，缺了它模型只会把线索复述一遍。
        guidance.append(
            "用户给的是**读音线索**（罗马音 / 空耳），不是成品字幕文本。"
            "你的任务是把这个读音还原成最可能的日语表记，再结合前后文与 A/B 校正；"
            "线索里的拉丁字母和中文只是发音提示，绝不能出现在输出里。"
        )
    elif hint_kind == "mixed" and lang == "ja":
        guidance.append(
            "用户提供了混合听音线索（可能同时包含零散空耳发音、中文谐音与自然语言语义推测）。"
            "请先理解用户的自然语言意图与发音提示，结合前后文还原成最自然的日语表记；"
            "不要把中文说明字面当成空耳直译，也绝不在输出里照抄线索里的中文或拉丁字母。"
        )
    elif has_hint:
        guidance.append(
            "用户提供了听音线索（可能是描述、补字或对上一轮的纠正）；"
            "线索用来定位发音与用词，不是最终文本，不要照抄线索里的原话。"
        )
    if candidate:
        guidance.append(
            f"按罗马音机械切出的参考假名是「{candidate}」：它只保证读音对得上，"
            "断词、汉字和助词都可能是错的，请结合上下文改写为正确的日语。"
        )
    if has_history:
        guidance.append(
            "这是多轮追问：之前的「AI」回复是前几轮你自己给出的**未确认草稿**，"
            "不是用户认可的事实；若本轮线索或上下文与之冲突，以本轮材料为准。"
        )
    if mode != "blind":
        guidance.append("有前后文时，保持人物称呼、口吻与话题连贯。")
    guidance_text = "\n".join(f"- {line}" for line in guidance)

    json_contract = (
        f'严格输出 JSON，不要 markdown 代码块：{{"note": "先用不超过 60 字拆解空耳读音并结合上下文语义推理", "text": "最终{target}文本"}}'
        if note_first
        else '严格输出 JSON，不要 markdown 代码块：{"text": "...", "note": "不超过 40 字的判断理由"}'
    )

    return f"""{base}

{mode_line}

{rules}
{mode_guard}
{guidance_text}
{script_rule}
- 文本可能很短（一个词或一句口头禅）；不要为了通顺补写没有依据的内容。
- 只输出这一句的{target}文本：不要时间码、不要解释、不要翻译、不要补句号、不要输出前后文。
{json_contract}"""


def _user_prefix(mode: str) -> str:
    return {
        "dual": "以下是同一句音频的两个转写版本与它的上下文。请按系统要求只判定这一句。",
        "same": "以下是同一句音频目前一致的转写版本与它的上下文。请按系统要求复核这一句。",
        "single": "以下是同一句音频目前唯一识别到的文本与它的上下文。请按系统要求补全或纠错这一句。",
        "blind": "两个引擎都没有识别到这一句的文本。请根据上下文与听音线索，只还原这一句。",
    }[mode]


#: 罗马音 / 拉丁串里「明显不像日语表记」的证据：连续 3 个拉丁字母。
_FOREIGN_RUN_RE = re.compile(r"[A-Za-z]{3,}")


def looks_like_romaji(text: str) -> bool:
    """这段文本是罗马音 / 拉丁串而不是日语表记（用来识别被污染的 A/B）。"""
    value = str(text or "")
    if not value.strip():
        return False
    if not _FOREIGN_RUN_RE.search(value):
        return False
    kana = len(re.findall(r"[\u3040-\u30ff]", value))
    return kana == 0


def expects_japanese_script(*, lang: str, hint: str) -> bool:
    """这次判定是否应该要求「输出必须是日语表记」。

    **只看用户给了什么线索，不看 A/B 长什么样。** 两个理由：

    - 日语片里整句是英文的场景真实存在（OP 歌词、主角喊「OK」「STOP」、外来语标题卡），
      按「A/B 是拉丁字母」开闸门会把这些正常台词一并判失败；
    - 「A/B 被拉丁串污染」这件事本身已经由提示词侧处理（``ab_is_foreign`` 放开
      「整句重写」的限制），不需要在结果侧再猜一次。

    真正的判据是**任务形态**：用户给的是读音线索（罗马音 / 空耳 / 中文谐音）时，
    任务就是「读音 → 日语表记」，此时输出拉丁字母一定是没做对。
    """
    if normalize_lang(lang) != "ja":
        return False
    clue = _clean_text(hint)
    if not clue:
        return False
    return is_latin_hint(clue) or bool(re.search(r"[\u4e00-\u9fff]", clue))


def build_prompt(
    *,
    lang: str,
    text_a: str,
    text_b: str,
    before: object = (),
    after: object = (),
    hint: str = "",
    history: object = (),
    no_think: bool = False,
    note_first: bool = False,
) -> tuple[str, str]:
    """构造 (system, user)。user 里只有文本，**绝不**出现时间码。

    ``no_think=True`` 会在 user 末尾追加 Qwen3 的 ``/no_think`` 软开关。本地
    Qwen 推理模型（如 LM Studio 里的 Qwen3.8）默认只把推理写进
    ``reasoning_content``、content 为空；关掉思考后才会稳定输出最终 JSON。

    听音线索若是读音（罗马音 / 空耳 / 中文谐音），会额外带上一段确定性假名候选，
    把「开放生成」压成「受限改写」；候选不可靠时宁可不给。
    """
    code = normalize_lang(lang)
    a = _clean_text(text_a)[:MAX_TEXT_CHARS]
    b = _clean_text(text_b)[:MAX_TEXT_CHARS]
    clue = _clean_text(hint)[:MAX_HINT_CHARS]
    mode = _materials_mode(a, b)
    before_texts = _clean_context(before, keep_nearest=True)
    after_texts = _clean_context(after, keep_nearest=False)
    has_context = bool(before_texts or after_texts)
    messages = _clean_history(history)

    # 空耳任务只在日语车道启用：中文素材的读音线索不是这条链路要解决的问题，
    # 硬加一条「必须输出假名」的规则会反伤中文稿。
    hint_kind = _classify_hint(clue)
    candidate = candidate_line(clue) if (clue and code == "ja") else ""
    if candidate and candidate in (a, b):
        candidate = ""  # 候选等于 A/B 时没有信息量，只会挤占预算
    ab_is_foreign = code == "ja" and (looks_like_romaji(a) or looks_like_romaji(b))

    # 先扣掉当前材料与标题开销，再把剩余预算分给追问记录和上下文：有上下文时
    # 历史最多拿一半，剩下给前后文；没有上下文时历史可拿满，避免多轮对话被截空。
    fixed = len(a) + len(b) + len(clue) + len(candidate)
    available = max(0, MAX_USER_CHARS - fixed - 140)
    history_budget = min(MAX_HISTORY_CHARS, available // 2 if has_context else available)
    messages = _fit_history(messages, history_budget)
    remaining = max(0, available - _history_chars(messages))
    before_texts, after_texts = _context_within(
        before_texts, after_texts, min(MAX_CONTEXT_TOTAL_CHARS, remaining)
    )

    sections: list[str] = []
    if before_texts:
        sections.append("【前文】\n" + "\n".join(before_texts))
    if a and b:
        sections.append("【A 版】\n" + a)
        sections.append("【B 版】\n" + b)
    elif a or b:
        label = "A 版" if a else "B 版"
        sections.append(f"【识别结果（{label}）】\n{a or b}")
        sections.append("【另一版】\n（空：这个引擎没有识别到内容）")
    else:
        sections.append("【识别结果】\n两个引擎都没有识别到内容。")
    if messages:
        lines = ["【之前的追问（越靠后越新）】"]
        for item in messages:
            label = "用户：" if item["role"] == "user" else "AI："
            prefix = "AI（未确认草稿）：" if item["role"] == "assistant" else label
            lines.append(prefix + item["text"])
        sections.append("\n".join(lines))
    if clue:
        hint_title = (
            "【听音线索（用户最新补充的读音）】"
            if hint_kind == "romaji"
            else "【用户线索（发音提示 / 语义推测）】"
        )
        sections.append(hint_title + "\n" + clue)
    if candidate:
        sections.append(
            "【按罗马音机械切出的假名候选（仅供参考，断词与汉字可能错）】\n" + candidate
        )
    if after_texts:
        sections.append("【后文】\n" + "\n".join(after_texts))

    user = _user_prefix(mode) + "\n\n" + "\n\n".join(sections)
    if no_think:
        user += "\n\n/no_think"
    system = _system_prompt(
        code,
        mode=mode,
        has_hint=bool(clue),
        has_history=bool(messages),
        hint_kind=hint_kind,
        candidate=candidate,
        ab_is_foreign=ab_is_foreign,
        note_first=note_first,
    )
    return system, user


STRICT_HINT = (
    "\n\n上一次输出不符合格式。必须只返回一个 JSON 对象："
    '{"text": "这一句的文本", "note": "不超过 40 字的理由"}；'
    "text 不能为空，不能含时间码，不能输出解释或 markdown 代码块。"
)

#: 输出是罗马音 / 拉丁串时的定向重问（与格式问题分开，避免模型以为只是格式错）。
STRICT_SCRIPT_HINT = (
    "\n\n上一次输出是罗马音或拉丁字母，不是日语表记。"
    "请把读音还原成正确的日语（平假名 / 片假名 / 汉字混写）后重新输出同一个 JSON："
    '{"text": "日语表记的句子", "note": "不超过 40 字的理由"}；'
    "text 里不许出现任何拉丁字母，也不许照抄线索原文。"
)


class ScriptMismatch(ArbitrationError):
    """模型把读音线索原样交了回来（罗马音 / 拉丁串），不是可用字幕。

    单独成类是为了让上层选「定向重问」（``STRICT_SCRIPT_HINT``）而不是通用格式重问，
    也便于批次车道把它降级成「保留原稿」而不是整批失败。
    """


def parse_result(
    data: object,
    *,
    lang: str = "",
    text_a: str = "",
    text_b: str = "",
    hint: str = "",
) -> dict:
    """校验模型结果，返回 ``{"text": ..., "note": ...}``。

    传入 ``text_a`` / ``text_b`` / ``hint`` 时多一道文字系统闸门（见
    :func:`expects_japanese_script`）：模型把读音线索原样交回来时判失败，交给上层
    定向重问。这是「空耳 → 日语」链路的最后一道防线——没有它，
    ``Hola, Kong Na Ji Su Lu No`` 会被当成合法结果写进字幕，采纳后污染 A 版，
    下一轮再也改不动（2026-12-09 用户报障）。

    闸门只在「用户给了读音线索」或「A/B 已被拉丁串污染」时生效：日语片里整句是
    英文的正常场景（OP 歌词、喊 OK）仍然放行。
    """
    if not isinstance(data, dict):
        raise ArbitrationError("模型应返回一个 JSON 对象")
    raw_text = data.get("text")
    if not isinstance(raw_text, str):
        raise ArbitrationError("模型结果缺少 text")
    text = _clean_text(raw_text)
    if not text:
        raise ArbitrationError("模型返回的文本为空")
    if len(text) > MAX_TEXT_CHARS:
        raise ArbitrationError("模型返回的文本太长")
    if _ARROW_RE.search(text) or _SRT_TIME_RE.search(text):
        raise ArbitrationError("模型返回的文本里带了时间码")
    if looks_like_romaji(text) and expects_japanese_script(lang=lang, hint=hint):
        raise ScriptMismatch("模型返回的是罗马音 / 拉丁字母，不是日语表记")

    note = _clean_text(data.get("note"))
    if len(note) > MAX_NOTE_CHARS:
        note = note[:MAX_NOTE_CHARS].rstrip()
    return {"text": text, "note": note}
