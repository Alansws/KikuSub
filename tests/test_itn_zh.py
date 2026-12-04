"""中文 ITN（逆文本归一化）单元测试。"""

from __future__ import annotations

from core.itn_zh import normalize_zh_text


def test_percentages_and_decimals():
    assert normalize_zh_text("一共才消耗了百分之九的额度啊") == "一共才消耗了9%的额度啊"
    assert normalize_zh_text("缓存命中都在百分之九十以上") == "缓存命中都在90%以上"
    assert normalize_zh_text("逼近百分之九十八") == "逼近98%"
    assert normalize_zh_text("缓存命中是百分之零啊") == "缓存命中是0%啊"
    assert normalize_zh_text("增长了百分之三点五") == "增长了3.5%"


def test_times_and_dates():
    assert normalize_zh_text("十一点三十九到十一点四十一分") == "11:39到11:41"
    assert normalize_zh_text("十二点零二") == "12:02"
    assert normalize_zh_text("二零二六年十月三号") == "2026年10月3号"
    assert normalize_zh_text("十二月四日") == "12月4日"


def test_units_and_esim():
    assert normalize_zh_text("大概三十九 K 的 TOKEN") == "大概39K 的 TOKEN"
    assert normalize_zh_text("我这五小时一共才用七天额度，差二十倍") == "我这5小时一共才用7天额度，差20倍"
    assert normalize_zh_text("国内的 E SIM 卡") == "国内的 eSIM 卡"


def test_common_colloquial_words_are_not_corrupted():
    # 绝不能把高频口语词和成语中的汉字数字误改成阿拉伯数字
    samples = [
        "一个人一般一直在一起，稍微等一下",
        "第一点，万一出现问题，千万不要慌",
        "十分感谢，这两个方法都一样",
        "一步一步教我，跑一周左右",
    ]
    for s in samples:
        assert normalize_zh_text(s) == s
