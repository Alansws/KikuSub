"""译文轨数据结构与 AI 初译源句一致性对齐逻辑。

从 `server/sessions.py` 抽离，一方面降低大文件行数，另一方面把
`ai_initial` 与其对应原文快照 `ai_initial_base` 的维护规则收口在一处。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from core.i18n import is_punctuation_only_change

# 每个语种独立保留多少步"上一次的译文"。译文不走 review_cues 的撤销栈（D-3），
# 否则改一句原文会把整条时间轴的撤销历史搅乱。
TRACK_UNDO_LIMIT = 20


def is_ai_initial_source_valid(ai_initial_base: str, current_jp: str) -> bool:
    """判断某条 AI 初译对应的原文快照是否仍与当前日语原文语义一致。

    - 快照为空串：返回 ``True``（向后兼容无基线旧数据，由调用方决定是否要求非空）；
    - 去除首尾空白后完全一致：返回 ``True``；
    - 仅标点 / 空白变化（`is_punctuation_only_change`）：返回 ``True``；
    - 其他情形：返回 ``False``（原文发生实质修改）。
    """
    base = str(ai_initial_base or "")
    jp = str(current_jp or "")
    if not base.strip():
        return True
    if base.strip() == jp.strip():
        return True
    return is_punctuation_only_change(base, jp)


def _align_ai_initial_pair(
    previous: "TranslationTrack | None",
    track: "TranslationTrack",
    *,
    ai_initial: list[str] | None = None,
    ai_indices: set[int] | None = None,
    current_cues_texts: list[str] | None = None,
) -> tuple[list[str], list[str]]:
    """同时算出这一轨的 ``(ai_initial, ai_initial_base)``（均与 ``texts`` 等长）。"""
    count = len(track.texts)
    if current_cues_texts is not None and len(current_cues_texts) == count:
        source_texts = [str(item or "") for item in current_cues_texts]
    elif len(track.base) == count:
        source_texts = [str(item or "") for item in track.base]
    else:
        source_texts = [
            str(current_cues_texts[i] if current_cues_texts and i < len(current_cues_texts) else "")
            for i in range(count)
        ]

    base_ai = ["" for _ in range(count)]
    base_src = ["" for _ in range(count)]
    if previous is not None and len(previous.ai_initial) == count:
        base_ai = list(previous.ai_initial)
        if len(previous.ai_initial_base) == count:
            base_src = list(previous.ai_initial_base)
    elif len(track.ai_initial) == count:
        # 例如伴生 .i18n.json 恢复时 previous 为 None，保留 track 自身已有的初译快照。
        base_ai = list(track.ai_initial)
        if len(track.ai_initial_base) == count:
            base_src = list(track.ai_initial_base)

    if ai_initial is not None:
        incoming = [str(item or "") for item in ai_initial]
        new_ai = [incoming[i] if i < len(incoming) else "" for i in range(count)]
        new_src = [source_texts[i] if new_ai[i].strip() else "" for i in range(count)]
        return new_ai, new_src

    if ai_indices is None:
        # 没给来源：这轨的 ai_initial 不是本次产生的（草稿恢复 / 历史回滚），
        # 只做长度对齐，绝不拿「当前译文」冒充 AI 初译。
        return base_ai, base_src

    for index in sorted(ai_indices):
        if not (0 <= index < count):
            continue
        text = track.texts[index]
        if not text.strip():
            continue
        if not base_ai[index].strip() or not is_ai_initial_source_valid(
            base_src[index], source_texts[index]
        ):
            base_ai[index] = text
            base_src[index] = source_texts[index]
    return base_ai, base_src


def _align_ai_initial(
    previous: "TranslationTrack | None",
    track: "TranslationTrack",
    *,
    ai_initial: list[str] | None = None,
    ai_indices: set[int] | None = None,
) -> list[str]:
    """算出这一轨的 `ai_initial`（与 `texts` 等长）。规则见 `set_translation`。"""
    aligned_ai, _aligned_src = _align_ai_initial_pair(
        previous, track, ai_initial=ai_initial, ai_indices=ai_indices
    )
    return aligned_ai


def _copy_tracks(tracks: dict[str, "TranslationTrack"]) -> dict[str, "TranslationTrack"]:
    """译文轨快照：结构性编辑与撤销必须一起回滚，否则时间轴与译文会错位。"""
    return {lang: track.copy() for lang, track in tracks.items()}


@dataclass
class TranslationTrack:
    """一个语种的译文轨：与 review_cues **逐条对齐**。

    ``base`` 是生成时的原文快照，用来算"哪几条译文已经过期"（`core.i18n.stale_indices`）。
    结构性编辑（插入 / 删除 / 切割 / 合并）必须同步搬动轨里对应位置的条目，
    否则删一句原文就会让后面所有译文整体错位一条。
    """

    lang: str
    texts: list[str]
    base: list[str]
    created_at: float = field(default_factory=time.time)
    entry: str = "in-app"
    #: **AI 初译**快照（与 `texts` 逐条对齐，缺省空串）：
    #: 「AI 初译 vs 人工精修」的差异是翻译风格库的采集源（执行方案 §4.2）。
    #: 人工 `patch_translation` 永不覆盖它；整轨 AI 应用 / 补译才写入。
    ai_initial: list[str] = field(default_factory=list)
    #: **AI 初译对应的日语原文快照**（与 `texts` 逐条对齐，缺省空串）：
    #: 仅在写入 `ai_initial` 时同步记录；`patch_translation` 永不覆盖。
    #: 用于校验 `ai_initial` 是否仍对应当前日语原文，防止修改/拆并原文后误收割。
    ai_initial_base: list[str] = field(default_factory=list)

    def copy(self) -> "TranslationTrack":
        return TranslationTrack(
            lang=self.lang,
            texts=list(self.texts),
            base=list(self.base),
            created_at=self.created_at,
            entry=self.entry,
            ai_initial=list(self.ai_initial),
            ai_initial_base=list(self.ai_initial_base),
        )

    def to_dict(self) -> dict:
        return {
            "lang": self.lang,
            "texts": list(self.texts),
            "base": list(self.base),
            "ai_initial": list(self.ai_initial),
            "ai_initial_base": list(self.ai_initial_base),
            "created_at": self.created_at,
            "entry": self.entry,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "TranslationTrack":
        texts = [str(t or "") for t in (data.get("texts") or [])]
        base = [str(t or "") for t in (data.get("base") or [])]
        ai_initial = [str(t or "") for t in (data.get("ai_initial") or [])]
        if len(ai_initial) != len(texts):
            # 旧快照没有这个字段：长度对不齐就整段丢弃，绝不让错位的「AI 初译」
            # 贴到别的句子上（宁可没有候选，也不产出错误的三元组）。
            ai_initial = ["" for _ in texts]
        raw_ai_base = data.get("ai_initial_base")
        if isinstance(raw_ai_base, list) and len(raw_ai_base) == len(texts):
            ai_initial_base = [str(t or "") for t in raw_ai_base]
        elif len(base) == len(texts):
            # 老工程迁移：按 ai_initial 非空位继承 base
            ai_initial_base = [
                base[i] if ai_initial[i].strip() else "" for i in range(len(texts))
            ]
        else:
            ai_initial_base = ["" for _ in texts]
        return cls(
            lang=str(data.get("lang") or ""),
            texts=texts,
            base=base,
            created_at=float(data.get("created_at") or time.time()),
            entry=str(data.get("entry") or "in-app"),
            ai_initial=ai_initial,
            ai_initial_base=ai_initial_base,
        )
