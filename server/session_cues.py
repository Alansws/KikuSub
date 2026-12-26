"""会话字幕表 CRUD、区间替换与译文轨同步协作者（Package 3）。"""

from __future__ import annotations
import copy
import uuid
from core.sensitive import MODE_STANDARD

import logging
import time

from core.i18n import is_punctuation_only_change, rebase_punctuation_base, remap_track
from core.review_flags import (
    assign_missing_ids,
    drop_flags,
    fresh_id_for,
    merge_flags,
    split_flag,
)
from core.subtitles import SubtitleCue, join_cue_texts
from .chapter_leases import assert_session_writable
from .translation_track import TRACK_UNDO_LIMIT, TranslationTrack, _align_ai_initial_pair

log = logging.getLogger("kikusub.workspace")

def _copy(cues: list[SubtitleCue]) -> list[SubtitleCue]:
    """历史快照 / 整表替换用的深拷贝：**id 必须一起带过去**（2026-12-08）。

    疑难句标记按 id 跟随字幕；快照里丢掉 id 会让「撤销一次编辑」后标记全部失效。
    缺 id 的旧数据在这里统一补号（`core.review_flags.assign_missing_ids`），
    所以任何拿到 cues 的地方都不必再关心「有没有 id」。
    """
    return assign_missing_ids(
        [
            SubtitleCue(start=c.start, end=c.end, text=c.text, confidence=c.confidence, id=c.id)
            for c in cues
        ]
    )

def _table_signature(cues: list[SubtitleCue]) -> tuple[tuple[float, float, str], ...]:
    """整表签名：判断一次替换到底有没有改动（毫秒级比较，避免浮点噪声）。"""
    return tuple((round(cue.start, 3), round(cue.end, 3), cue.text) for cue in cues)

def _inherit_missing_ids(previous: list[SubtitleCue], incoming: list[SubtitleCue]) -> None:
    """整表替换的防御兜底：来稿带头一条 id 都没有时，按同下标继承旧 id（原地写回）。

    这是给「只改时间 / 只改标点」的旧客户端与旧外挂用的：它们整表回传时不带 id，
    服务端按内容重算会得到全新 id，疑难句标记随即全部丢失。条数一致且**同一句**
    才继承——文本与起止两项全变说明那是另一句话，继承会把标记贴到错误的句子上。
    来稿只要带了任何一个 id，就认为它是懂 id 的新客户端，不做任何猜测。
    """
    if not previous or len(previous) != len(incoming):
        return
    if any(str(cue.id or "").strip() for cue in incoming):
        return
    for old, new in zip(previous, incoming):
        old_id = str(old.id or "").strip()
        if not old_id:
            continue
        same_text = str(old.text or "") == str(new.text or "")
        same_time = (
            round(float(old.start), 3),
            round(float(old.end), 3),
        ) == (
            round(float(new.start), 3),
            round(float(new.end), 3),
        )
        if same_text or same_time:
            new.id = old_id

def replace_review(
    self,
    cues: list[SubtitleCue],
    label: str = "替换全部字幕",
    *,
    source: dict | None = None,
    record: bool = True,
    keep_translations: bool = False,
) -> dict[str, list[int]]:
    """整表替换；``source`` 非空时同步改写这张表的来源。

    来源必须和字幕一起进历史：先导入 A、再导入 B、再 ⌘Z 时，回退的是
    「B 的字幕 + B 的来源」，不能只回退字幕而让检查器继续把 B 当当前文件。
    普通编辑（AI 应用、查找替换）不传 ``source``，保留原来源。

    条数变了的整表替换会让任何旧译文轨无法逐条对齐，这里统一丢弃错位的轨；
    条数没变的替换保留轨（内容变化由 stale 计算如实反映）。**只动句读**的
    改动不算原文过期，会在压历史之前把 base 静默对齐（见
    :func:`core.i18n.rebase_punctuation_base`）。

    ``keep_translations`` 只给**局部转写**（核对台的「转写选区 / 重转此句」）
    用：条数变了也不丢轨，按 :func:`core.i18n.remap_track` 的规则搬移，
    区间外条目的译文一条不动，新条目留空待译。整片重转不能开——时间轴全变了，
    搬过去只会把上一版的译文塞给新一版的句子。

    返回 ``{语种: 被对齐的下标}``，路由把它放进快照，渲染层据此就地更新本地
    base（不能靠重拉全量轨：那会把正在编辑的输入框回灌）。

    疑难句标记（2026-12-08）：整表替换只在 id 能匹配时保留标记。按内容补出的
    确定性 id 让「导入同一份 SRT 再撤销」这类操作保留标记；真正换了一版稿
    （id 全换、文本也变）时标记会被清除，路由据 ``uncertain_dropped`` 提示用户。
    """
    assert_session_writable(self, "replace_review")
    with self.lock:
        self._ensure_baseline()
        previous = self.review_cues
        had_translations = bool(self.translations)
        _inherit_missing_ids(previous, cues)
        self.review_cues = _copy(cues)
        before_flags = len(self.uncertain)
        self._rebuild_uncertain()
        self._refresh_bookmark_text()
        # 丢弃条数是「本次操作的说明」，不进历史；路由读它在提示里说清楚。
        self.last_uncertain_dropped = max(0, before_flags - len(self.uncertain))
        if source is not None:
            self.review_source = dict(source)
        if keep_translations and self.translations:
            self._remap_translations(previous)
            # 平移之后的旧版整轨已经对不上新表，撤销栈只能清掉。
            self._drop_translation_undo()
        else:
            self._drop_misaligned_translations()
        rebased = self.rebase_translation_base()
        if record:
            self._record(label)
        if had_translations or self.translations:
            self.bump("cues", "translations")
        else:
            self.bump("cues")
        return rebased

def replace_range(
    self,
    from_index: int,
    to_index: int,
    cues: list[SubtitleCue],
    label: str = "断句重排：覆盖本段",
    *,
    record: bool = True,
) -> dict:
    """按**原稿条目索引区间**换掉一段，段外条目原样保留。

    锚点必须是索引而不是模型给的时间：分段重排时两段的交界由原稿的切法决定，
    模型的时间漂移不该把邻段吃掉。返回被替换条数、新条数与被丢弃的译文轨。

    译文轨（2026-11-20 起）：条数变了也**不再整轨丢弃**。范围外的头部与尾部
    字幕原样保留，它们的译文按 ``delta`` 一起平移；范围内部的新条目译文置空
    （旧译文对不上新原文），若覆盖前后文本 1:1 相同则原译文保留。这样局部
    重排不会让后半片的译文全部消失；``⌘Z`` 仍由统一历史一次退回。
    """
    assert_session_writable(self, "replace_range")
    start = max(1, int(from_index))
    end = int(to_index)
    with self.lock:
        self._ensure_baseline()
        total = len(self.review_cues)
        if total <= 0:
            raise ValueError("当前没有字幕")
        end = min(total, end)
        if start > end:
            raise ValueError(f"片段范围不合法：第 {start}–{end} 条")
        before = total
        replaced = end - start + 1
        block = _copy(list(cues))
        merged = self.review_cues[: start - 1] + block + self.review_cues[end:]
        changed = _table_signature(merged) != _table_signature(self.review_cues)
        shifted = (
            self._shift_translations_for_range(self.review_cues, start, end, block)
            if changed
            else []
        )
        self.review_cues = merged
        # 重排换掉的这一段：标记跟着 id 走（区间外条目 untouched，区间内旧 id
        # 已经消失 → 它的标记一并清掉，避免指向不存在的句子）。
        self._rebuild_uncertain()
        dropped = sorted(self.translations)
        self._drop_misaligned_translations()
        dropped = [lang for lang in dropped if lang not in self.translations]
        if changed and (shifted or dropped):
            self._drop_translation_undo()
        if record and changed:
            self._record(label)
        if changed:
            if shifted or dropped or self.translations:
                self.bump("cues", "translations")
            else:
                self.bump("cues")
        return {
            "from": start,
            "to": end,
            "replaced": replaced,
            "inserted": len(block),
            "count": len(self.review_cues),
            "count_before": before,
            "changed": changed,
            "dropped_translations": dropped,
            "shifted_translations": shifted,
            "uncertain": copy.deepcopy(self.uncertain),
        }

def _remap_translations(self, old_cues: list[SubtitleCue]) -> None:
    """把现有各语种译文轨按 ``old_cues → review_cues`` 映射过去。

    规则在 :func:`core.i18n.remap_track`（纯函数、有单测）。这里只负责替换
    轨对象并保留 created_at / entry。
    """
    for lang, track in list(self.translations.items()):
        texts, base, _stats = remap_track(
            old_cues, self.review_cues, track.texts, track.base
        )
        # `ai_initial` 与 `ai_initial_base` 用同一套匹配搬迁（判断只依赖 cues，不依赖文本内容）。
        old_ai = track.ai_initial if len(track.ai_initial) == len(track.texts) else []
        old_ai_base = (
            track.ai_initial_base if len(track.ai_initial_base) == len(track.texts) else track.base
        )
        ai_initial, ai_initial_base, _stats2 = remap_track(
            old_cues,
            self.review_cues,
            old_ai,
            old_ai_base,
        )
        # remap_track 会把未匹配空槽的 out_base 初始化为 cue.text，这里必须归一化空位。
        ai_initial_base = [
            b if a.strip() else "" for a, b in zip(ai_initial, ai_initial_base)
        ]
        self.translations[lang] = TranslationTrack(
            lang=lang,
            texts=texts,
            base=base,
            created_at=track.created_at,
            entry=track.entry,
            ai_initial=ai_initial,
            ai_initial_base=ai_initial_base,
        )

def _shift_translations_for_range(
    self,
    old_cues: list[SubtitleCue],
    start: int,
    end: int,
    block: list[SubtitleCue],
) -> list[str]:
    """把范围外的译文按条目位移一起搬走，范围内新条目留空。

    ``start`` / ``end`` 是覆盖**前**的原稿区间（1 基、含两端）。返回被平移的
    语种列表。已经对不齐的旧轨不在这里处理，交给 ``_drop_misaligned_translations``。
    """
    total = len(old_cues)
    replaced = end - start + 1
    same_inside = len(block) == replaced and all(
        block[offset].text == old_cues[start - 1 + offset].text
        for offset in range(replaced)
    )
    shifted: list[str] = []
    for lang, track in list(self.translations.items()):
        if len(track.texts) != total:
            continue
        base = list(track.base[:total])
        if len(base) < total:
            base.extend([""] * (total - len(base)))
        old_ai = (
            list(track.ai_initial[:total])
            if len(track.ai_initial) == total
            else ["" for _ in range(total)]
        )
        old_ai_base = (
            list(track.ai_initial_base[:total])
            if len(track.ai_initial_base) == total
            else ["" for _ in range(total)]
        )
        if same_inside:
            mid_texts = list(track.texts[start - 1 : end])
            mid_base = base[start - 1 : end]
            mid_ai = old_ai[start - 1 : end]
            mid_ai_base = old_ai_base[start - 1 : end]
        else:
            mid_texts = ["" for _ in block]
            mid_base = [cue.text for cue in block]
            mid_ai = ["" for _ in block]
            mid_ai_base = ["" for _ in block]
        texts = list(track.texts[: start - 1]) + mid_texts + list(track.texts[end:])
        new_base = base[: start - 1] + mid_base + base[end:]
        ai_initial = old_ai[: start - 1] + mid_ai + old_ai[end:]
        ai_initial_base = old_ai_base[: start - 1] + mid_ai_base + old_ai_base[end:]
        self.translations[lang] = TranslationTrack(
            lang=lang,
            texts=texts,
            base=new_base,
            created_at=track.created_at,
            entry=track.entry,
            ai_initial=ai_initial,
            ai_initial_base=ai_initial_base,
        )
        self.translation_undo.pop(lang, None)
        shifted.append(lang)
    return shifted

def rebase_translation_base(self) -> dict[str, list[int]]:
    """把「只动句读」的原文同步进各语种译文 base，返回被对齐的下标。

    这不是一次编辑：不压历史、不改 `updated_at`。清理标点（整轨 replace-all）
    与手工改一条都走这里；恢复草稿后也调一次，把上一版留下的标点噪声清掉。
    """
    out: dict[str, list[int]] = {}
    with self.lock:
        for lang, track in self.translations.items():
            base, rebased = rebase_punctuation_base(self.review_cues, track.base)
            if rebased:
                track.base = base
                out[lang] = rebased
            for index, cue in enumerate(self.review_cues):
                if index >= len(track.ai_initial_base):
                    break
                ai_src = track.ai_initial_base[index]
                # 切忌对空串调 is_punctuation_only_change，否则纯标点句会误返 True。
                if ai_src.strip() and is_punctuation_only_change(ai_src, cue.text):
                    track.ai_initial_base[index] = cue.text
    return out

def _drop_misaligned_translations(self) -> None:
    """删掉条数已与字幕对不上的译文轨，绝不让错位的轨继续存在。"""
    count = len(self.review_cues)
    for lang in list(self.translations):
        if len(self.translations[lang].texts) != count:
            self.translations.pop(lang, None)
            self.translation_undo.pop(lang, None)

def _drop_translation_undo(self) -> None:
    """结构性编辑后旧版整轨已无法对齐，清掉该语种的整轨撤销栈。"""
    self.translation_undo.clear()

def _remove_translation_at(self, index: int) -> None:
    for track in self.translations.values():
        if 0 <= index < len(track.texts):
            del track.texts[index]
        if 0 <= index < len(track.base):
            del track.base[index]
        if 0 <= index < len(track.ai_initial):
            del track.ai_initial[index]
        if 0 <= index < len(track.ai_initial_base):
            del track.ai_initial_base[index]

def _insert_translation_at(self, index: int) -> None:
    for track in self.translations.values():
        pos = max(0, min(index, len(track.texts)))
        track.texts.insert(pos, "")
        pos_base = max(0, min(index, len(track.base)))
        track.base.insert(pos_base, "")
        pos_ai = max(0, min(index, len(track.ai_initial)))
        track.ai_initial.insert(pos_ai, "")
        pos_ai_base = max(0, min(index, len(track.ai_initial_base)))
        track.ai_initial_base.insert(pos_ai_base, "")

def update_cue(
    self,
    index: int,
    start: float,
    end: float,
    text: str,
    label: str = "",
) -> dict[str, list[int]] | None:
    """改一条字幕。越界返回 ``None``；否则返回被静默对齐的译文 base。

    只改标点 / 空白时不算「原文改了」：base 跟着更新，译文的过期提示不弹。
    """
    assert_session_writable(self, "update_cue")
    with self.lock:
        if not 0 <= index < len(self.review_cues):
            return None
        self._ensure_baseline()
        # 改文字 / 改时间但 id 不变：疑难标记继续跟着这一句（锚点刷新）。
        self.review_cues[index] = SubtitleCue(
            start=start, end=end, text=text, id=self.review_cues[index].id
        )
        self._rebuild_uncertain()
        rebased = self.rebase_translation_base()
        self._record(
            label or f"修改第 {index + 1} 条",
            coalesce=f"cue:{self.review_cues[index].id}",
            focus_index=index,
            focus_time=round(float(start), 3),
        )
        if self.translations:
            self.bump("cues", "translations")
        else:
            self.bump("cues")
        return rebased

def delete_cue(self, index: int, label: str = "") -> bool:
    """删除一条：译文轨同步删掉同一位置，后面的译文不会整体前移一条。"""
    assert_session_writable(self, "delete_cue")
    with self.lock:
        if not 0 <= index < len(self.review_cues):
            return False
        self._ensure_baseline()
        gone = self.review_cues[index].id
        deleted_start = self.review_cues[index].start
        del self.review_cues[index]
        self._remove_translation_at(index)
        self._drop_translation_undo()
        # 删掉的那句话没了：指向它的疑难标记一并消失（不留悬空 id）。
        self.uncertain = drop_flags(self.uncertain, [gone])
        self._persist_uncertain()
        self._record(
            label or f"删除第 {index + 1} 条",
            focus_index=min(index, len(self.review_cues) - 1) if self.review_cues else None,
            focus_time=round(float(deleted_start), 3),
        )
        if self.translations:
            self.bump("cues", "translations")
        else:
            self.bump("cues")
        return True

def delete_cues(self, indices: list[int], label: str = "") -> int:
    """批量删除（底部轨道多选）：一次历史、译文轨同步。返回实际删除条数。"""
    assert_session_writable(self, "delete_cues")
    with self.lock:
        valid = sorted(
            {int(i) for i in indices if 0 <= int(i) < len(self.review_cues)},
            reverse=True,
        )
        if not valid:
            return 0
        self._ensure_baseline()
        gone = [self.review_cues[index].id for index in valid]
        for index in valid:
            del self.review_cues[index]
            self._remove_translation_at(index)
        self._drop_translation_undo()
        self.uncertain = drop_flags(self.uncertain, gone)
        self._persist_uncertain()
        text = label or f"删除选中的 {len(valid)} 条字幕"
        self._record(text)
        if self.translations:
            self.bump("cues", "translations")
        else:
            self.bump("cues")
        return len(valid)

def insert_cue(
    self,
    index: int,
    start: float,
    end: float,
    text: str,
    label: str = "",
    translations: dict[str, dict[str, str]] | None = None,
) -> bool:
    """插入一条：译文轨在同一位置插入空占位，后续条目不会错位。

    ``translations`` 是「复制 / 粘贴一条带译文的字幕」用的：只覆盖**当前
    会话已存在**的语种；不存在的 lang 直接忽略，绝不凭空新建一条残缺的轨。
    每个语种的 ``base`` 原样写回，过期状态不会被粘贴洗掉。
    """
    assert_session_writable(self, "insert_cue")
    with self.lock:
        if not 0 <= index <= len(self.review_cues):
            return False
        self._ensure_baseline()
        self.review_cues.insert(
            index,
            SubtitleCue(
                start=start,
                end=end,
                text=text,
                id=fresh_id_for(start, end, text, self.review_cues),
            ),
        )
        self._insert_translation_at(index)
        for lang, item in (translations or {}).items():
            track = self.translations.get(lang)
            if track is None or not 0 <= index < len(track.texts):
                continue
            track.texts[index] = str(item.get("text", ""))
            while len(track.ai_initial) < len(track.texts):
                track.ai_initial.append("")
            while len(track.ai_initial_base) < len(track.texts):
                track.ai_initial_base.append("")
            if 0 <= index < len(track.base):
                track.base[index] = str(item.get("base", track.texts[index]))
        self._drop_translation_undo()
        self._record(
            label or f"插入第 {index + 1} 条",
            focus_index=index,
            focus_time=round(float(start), 3),
        )
        if self.translations:
            self.bump("cues", "translations")
        else:
            self.bump("cues")
        return True

def split_cue(self, index: int, at: float, min_duration: float = 0.05) -> int:
    """在 ``at`` 处把一条字幕切成两条；两段都保留完整原文。

    用户明确要求切开后两段都先保留原句（若自动判断断点内容不可靠），
    再由用户分别删减。译文同样复制一份，双语轨道不会错位。
    返回新插入的后半段下标；失败返回 -1。
    """
    assert_session_writable(self, "split_cue")
    with self.lock:
        if not 0 <= index < len(self.review_cues):
            return -1
        cue = self.review_cues[index]
        span = cue.end - cue.start
        if span <= min_duration * 2:
            return -1
        point = max(cue.start + min_duration, min(cue.end - min_duration, float(at)))
        if point - cue.start < min_duration or cue.end - point < min_duration:
            return -1
        self._ensure_baseline()
        # 前半段留住原 id（它的起点没变）；后半段拿新 id。
        right_id = fresh_id_for(point, cue.end, cue.text, self.review_cues)
        left = SubtitleCue(
            start=cue.start, end=round(point, 3), text=cue.text, id=cue.id
        )
        right = SubtitleCue(
            start=round(point, 3), end=cue.end, text=cue.text, id=right_id
        )
        self.review_cues[index] = left
        self.review_cues.insert(index + 1, right)
        # 疑点静默丢失比多标一句更糟：两段都继承标记。
        self.uncertain = split_flag(self.uncertain, cue, right, at=time.time())
        self._persist_uncertain()
        for track in self.translations.values():
            text = track.texts[index] if 0 <= index < len(track.texts) else ""
            track.texts.insert(index + 1, text)
            base = track.base[index] if 0 <= index < len(track.base) else ""
            track.base.insert(index + 1, base)
            # 拆分后两半原文都将变短，旧 AI 初译不再对应任意一半，直接置空避免伪三元组。
            while len(track.ai_initial) < len(track.texts) - 1:
                track.ai_initial.append("")
            while len(track.ai_initial_base) < len(track.texts) - 1:
                track.ai_initial_base.append("")
            if 0 <= index < len(track.ai_initial):
                track.ai_initial[index] = ""
            track.ai_initial.insert(index + 1, "")
            if 0 <= index < len(track.ai_initial_base):
                track.ai_initial_base[index] = ""
            track.ai_initial_base.insert(index + 1, "")
        self._drop_translation_undo()
        self._record(
            f"切割第 {index + 1} 条字幕",
            focus_index=index,
            focus_time=round(float(cue.start), 3),
        )
        if self.translations:
            self.bump("cues", "translations")
        else:
            self.bump("cues")
        return index + 1

def merge_cues(self, indices: list[int]) -> int:
    """把连续的多条字幕合并成一条（区间取首尾，文本按顺序拼接）。

    双语时译文按同样规则拼接，合并后仍然逐条对齐。返回合并后的下标；
    不足两条或下标不连续时返回 -1。
    """
    assert_session_writable(self, "merge_cues")
    with self.lock:
        ordered = sorted({int(i) for i in indices})
        if len(ordered) < 2:
            return -1
        first, last = ordered[0], ordered[-1]
        if ordered != list(range(first, last + 1)):
            return -1
        if first < 0 or last >= len(self.review_cues):
            return -1
        self._ensure_baseline()
        span = self.review_cues[first:last + 1]
        merged = SubtitleCue(
            start=span[0].start,
            end=span[-1].end,
            text=join_cue_texts([cue.text for cue in span]),
            id=span[0].id,
        )
        self.review_cues[first:last + 1] = [merged]
        self.uncertain = merge_flags(
            self.uncertain, span, merged, at=time.time()
        )
        self._persist_uncertain()
        count = last - first + 1
        for track in self.translations.values():
            texts = track.texts[first:last + 1]
            bases = track.base[first:last + 1]
            track.texts[first:last + 1] = [join_cue_texts(texts)]
            track.base[first:last + 1] = [join_cue_texts(bases)]
            # 合并后的长句从未由 AI 整体翻译过，直接作废旧初译。
            while len(track.ai_initial) < len(track.texts) + count - 1:
                track.ai_initial.append("")
            while len(track.ai_initial_base) < len(track.texts) + count - 1:
                track.ai_initial_base.append("")
            track.ai_initial[first:last + 1] = [""]
            track.ai_initial_base[first:last + 1] = [""]
        self._drop_translation_undo()
        self._record(
            f"合并 {count} 条字幕",
            focus_index=first,
            focus_time=round(float(merged.start), 3),
        )
        if self.translations:
            self.bump("cues", "translations")
        else:
            self.bump("cues")
        return first

def clear_review(self, label: str = "清空全部字幕") -> None:
    assert_session_writable(self, "clear_review")
    with self.lock:
        self._ensure_baseline()
        had_translations = bool(self.translations)
        self.review_cues = []
        # 字幕清空后旧来源（哪次转写 / 哪个导入文件）已经无意义；
        # 检查器不该继续展示那份报告或参数。
        self.review_source = {}
        self.translations.clear()
        self.translation_undo.clear()
        # 疑难标记指向的句子已经没了，一起清空（边车同步，重启后不会诈尸）。
        self.uncertain = []
        self._persist_uncertain()
        self._record(label)
        if had_translations:
            self.bump("cues", "translations")
        else:
            self.bump("cues")

def reset_for_media(self) -> None:
    """换片：清空上一部片的所有字幕、译文、历史与来源，绝不串片。

    第二版稿只在**内存**里清掉；磁盘边车保留，切回原片时还能恢复。
    """
    with self.lock:
        self.alt_review = None
        self.alt_review_key = ""
        self.review_cues = []
        self.latest_cues = []
        self.translations.clear()
        self.translation_undo.clear()
        self.review_source = {}
        self.qa_payload = ""
        self.active_scope = None
        self.agent_activity = None
        self.agent_timeline.clear()
        self.recent_attempts.clear()
        self.diag_run_id = f"{time.strftime('%H%M%S')}-{uuid.uuid4().hex[:4]}"
        self.export_ui = {}
        self.ai_draft = {}
        self.chapters = []
        self.bookmark = {}
        self.uncertain = []
        self.mode = MODE_STANDARD
        self.mode_remembered = False
        self.playhead = 0.0
        self.track_pref = {}
        self._last_anomaly_scan = None
        self.history = []
        self.history_cursor = -1
        self._history_seq = 0
        self._last_persisted_history_seq = -1
        self._last_persisted_history_cursor = -1
        self._timeline_seq = 0
        self._last_persisted_timeline_seq = -1
        self._pending_auto_milestones.clear()
        self.chapter_leases.release(all_leases=True)
        self.bump("cues", "translations", "qa", "chapters", "glossary", "alt")

def set_translation(
    self,
    track: TranslationTrack,
    label: str = "应用译文",
    *,
    record: bool = True,
    remember: bool = True,
    ai_initial: list[str] | None = None,
    ai_indices: set[int] | None = None,
) -> None:
    """整轨替换；默认压一步统一历史。

    ``record=False`` 只用于「恢复草稿」这类已经在别处记过一步的批处理；
    ``remember=False`` 避免草稿恢复把旧版本塞进「撤销译文」按钮的栈。

    ``ai_initial`` / ``ai_indices``：本次写入的是不是「AI 初译」。
    - 显式给 ``ai_initial``：整段覆盖（新一轮整轨 AI 重译 / 粘贴外部译稿）；
    - 给 ``ai_indices``：只记这些位置（补译回填）；
    - 都不给：沿用上一轨的 `ai_initial`，上方空位用本次文本补齐（首次整轨应用）。
    人工改单句走 :meth:`patch_translation`，永不经过这里、也永不覆盖它。
    """
    assert_session_writable(self, "set_translation")
    with self.lock:
        if record:
            self._ensure_baseline()
        previous = self.translations.get(track.lang)
        if previous is not None and remember:
            stack = self.translation_undo.setdefault(track.lang, [])
            stack.append(previous.copy())
            if len(stack) > TRACK_UNDO_LIMIT:
                stack.pop(0)
        track.ai_initial, track.ai_initial_base = _align_ai_initial_pair(
            previous,
            track,
            ai_initial=ai_initial,
            ai_indices=ai_indices,
            current_cues_texts=[c.text for c in self.review_cues],
        )
        self.translations[track.lang] = track
        if record:
            self._record(label)
        self.bump("translations")

def undo_translation(self, lang: str) -> bool:
    """把该语种退回到上一版译文；这次退回本身也记一步，⌘Z 可再回来。"""
    assert_session_writable(self, "undo_translation")
    with self.lock:
        stack = self.translation_undo.get(lang) or []
        if not stack:
            return False
        self._ensure_baseline()
        self.translations[lang] = stack.pop()
        if not stack:
            self.translation_undo.pop(lang, None)
        self._record(f"撤回上一版 {lang} 译文")
        self.bump("translations")
        return True

def patch_translation(self, lang: str, index: int, text: str, label: str = "") -> bool:
    """改某一条译文（不动原文、不动时间轴），并压一步统一历史。

    人工改完译文就算「已同步」：把 ``base[index]`` 更新成当前原文，
    这样「原文改过了，译文可能需要同步」的提示会随这一次保存消失。
    """
    assert_session_writable(self, "patch_translation")
    with self.lock:
        track = self.translations.get(lang)
        if track is None or not 0 <= index < len(track.texts):
            return False
        text = str(text or "")
        cur_src = self.review_cues[index].text if 0 <= index < len(self.review_cues) else ""
        cur_base = track.base[index] if index < len(track.base) else ""
        if track.texts[index] == text and cur_base == cur_src:
            return True
        self._ensure_baseline()
        stack = self.translation_undo.setdefault(lang, [])
        stack.append(track.copy())
        if len(stack) > TRACK_UNDO_LIMIT:
            stack.pop(0)
        track.texts[index] = text
        while len(track.base) < len(track.texts):
            track.base.append("")
        while len(track.ai_initial) < len(track.texts):
            track.ai_initial.append("")
        while len(track.ai_initial_base) < len(track.texts):
            track.ai_initial_base.append("")
        if 0 <= index < len(self.review_cues):
            track.base[index] = self.review_cues[index].text
        self._record(
            label or f"修改 {lang} 译文第 {index + 1} 条",
            focus_index=index,
            focus_time=round(float(self.review_cues[index].start), 3)
            if 0 <= index < len(self.review_cues)
            else None,
        )
        self.bump("translations")
        return True

def drop_translation(self, lang: str, label: str = "", *, record: bool = True) -> bool:
    assert_session_writable(self, "drop_translation")
    with self.lock:
        if lang not in self.translations:
            return False
        if record:
            self._ensure_baseline()
        self.translations.pop(lang, None)
        self.translation_undo.pop(lang, None)
        if record:
            self._record(label or f"删除 {lang} 译文")
        self.bump("translations")
        return True

def stale_translation(self, lang: str) -> list[int]:
    from core.i18n import stale_indices

    track = self.translations.get(lang)
    if track is None:
        return []
    return stale_indices(self.review_cues, track.base, track.texts)
