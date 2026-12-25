"""`core/export_codec.py` 的口径守卫（Wave 5 · W5-2 / W5-3 / W5-4）。

这一支只啃纯计算：不启动 FFmpeg、不需要字体、不读用户素材。它守的是
「参数表本身不会再把用户带进坑里」——具体是：

1. 安全滑杆两端不会产生 `RF > 26` / `VT q < 56` 的崩坏参数（旧的 0–100 曲线
   `51 - 0.35q` 在左端会给出 RF 51，纯马赛克）；
2. 感知 5 档跨编码器对齐，且旧 key 平滑映射（历史快照 / CLI 不破）；
3. 引擎三态（auto / hardware / software）生成的参数带 `-spatial_aq 1` /
   `-coder cabac`，高画质档不被 `-prio_speed 1` 降质；
4. ABR 的 `bpp` 护栏：过低回 `low` 且给出安全下限，高于原片 1.5 倍回 `high`；
5. 性能档位只影响线程 / 功耗 / nice，不改变画质参数。
"""

from __future__ import annotations

import pytest

from core import export_codec

CAPS = {"spatial_aq": True, "cabac": True, "main10": True}


# --------------------------------------------------------------- 安全滑杆


@pytest.mark.parametrize("quality", [-10, 0, 0.5, 1, 100, 250])
def test_slider_ends_never_collapse_into_mosaic(quality: float) -> None:
    for codec in ("h264", "hevc"):
        crf = export_codec.quality_to_crf(quality, codec)
        vt_q = export_codec.quality_to_vt_q(codec, quality)
        assert crf <= 27.0, (codec, quality, crf)
        assert 56 <= vt_q <= 84, (codec, quality, vt_q)


def test_slider_band_matches_the_declared_anchors() -> None:
    assert export_codec.quality_to_crf(1, "h264") == pytest.approx(25.0)
    assert export_codec.quality_to_crf(100, "h264") == pytest.approx(15.5)
    assert export_codec.quality_to_vt_q("h264", 1) == 58
    assert export_codec.quality_to_vt_q("h264", 100) == 84


def test_quality_scale_is_monotonic_across_the_band() -> None:
    values = [export_codec.quality_to_crf(q, "h264") for q in range(1, 101)]
    assert values == sorted(values, reverse=True)
    vt = [export_codec.quality_to_vt_q("h264", q) for q in range(1, 101)]
    assert vt == sorted(vt)


# --------------------------------------------------------------- 档位


def test_five_tiers_are_ordered_and_cross_encoder_aligned() -> None:
    keys = list(export_codec.QUALITY_TIERS)
    assert keys == ["compact", "standard", "high", "near_lossless", "archive"]
    qualities = [export_codec.QUALITY_TIERS[key]["quality"] for key in keys]
    assert qualities == sorted(qualities)
    crf_h264 = [export_codec.QUALITY_TIERS[key]["crf"]["h264"] for key in keys]
    crf_hevc = [export_codec.QUALITY_TIERS[key]["crf"]["hevc"] for key in keys]
    assert crf_h264 == sorted(crf_h264, reverse=True)
    assert crf_hevc == sorted(crf_hevc, reverse=True)
    # 每个档位的滑杆锚点必须真的换算成自己的原生刻度（否则档位与滑杆会脱节）。
    for key in keys:
        tier = export_codec.QUALITY_TIERS[key]
        assert export_codec.quality_to_crf(tier["quality"], "h264") == pytest.approx(
            tier["crf"]["h264"]
        )
        assert export_codec.quality_to_crf(tier["quality"], "hevc") == pytest.approx(
            tier["crf"]["hevc"]
        )
        assert export_codec.quality_to_vt_q("h264", tier["quality"]) == tier["vt_q"]


def test_legacy_preset_keys_are_aliases_not_new_tiers() -> None:
    assert set(export_codec.PRESETS) == set(export_codec.QUALITY_TIERS)
    assert "small" not in export_codec.PRESETS
    for legacy in export_codec.LEGACY_PRESET_ALIASES:
        assert export_codec.is_quality_tier(legacy)
    assert export_codec.resolve_preset("balanced") == "standard"
    assert not export_codec.is_quality_tier("turbo")


def test_nearest_tier_snaps_the_slider() -> None:
    assert export_codec.nearest_tier(12) == "compact"
    assert export_codec.nearest_tier(39) == "standard"
    assert export_codec.nearest_tier(60) == "high"
    assert export_codec.nearest_tier(100) == "archive"


# --------------------------------------------------------------- 编码引擎与参数


def test_auto_engine_matches_the_documented_strategy() -> None:
    assert export_codec.resolve_engine("hevc", "quality", "balanced", "auto", hw=True) == "hardware"
    assert export_codec.resolve_engine("h264", "bitrate", "balanced", "auto", hw=True) == "hardware"
    assert export_codec.resolve_engine("h264", "quality", "quiet", "auto", hw=True) == "hardware"
    assert export_codec.resolve_engine("h264", "quality", "balanced", "auto", hw=True) == "software"
    assert export_codec.resolve_engine("hevc", "quality", "max", "auto", hw=True) == "hardware"
    # 没有硬件（Linux / CI）时一律软编。
    assert export_codec.resolve_engine("hevc", "quality", "balanced", "auto", hw=False) == "software"
    # 显式选择优先于自动策略。
    assert export_codec.resolve_engine("hevc", "quality", "balanced", "software", hw=True) == "software"
    assert export_codec.resolve_engine("h264", "quality", "balanced", "hardware", hw=True) == "hardware"


def test_hardware_args_carry_aq_and_cabac() -> None:
    h264, _ = export_codec.encoder_args(
        0, codec="h264", rate_control="quality", quality=38,
        engine=export_codec.ENGINE_HARDWARE, features=CAPS, hw=True,
    )
    assert h264[h264.index("-spatial_aq") + 1] == "1"
    assert h264[h264.index("-coder") + 1] == "cabac"
    hevc, _ = export_codec.encoder_args(
        0, codec="hevc", rate_control="quality", quality=38,
        engine=export_codec.ENGINE_HARDWARE, features=CAPS, hw=True,
    )
    assert hevc[hevc.index("-spatial_aq") + 1] == "1"
    assert "-coder" not in hevc


def test_high_quality_tiers_never_get_prio_speed() -> None:
    for quality in (58, 79, 95):
        args, _ = export_codec.encoder_args(
            0, codec="hevc", rate_control="quality", quality=quality,
            performance="max", engine=export_codec.ENGINE_HARDWARE, features=CAPS, hw=True,
        )
        assert "-prio_speed" not in args
    # 码率优先的低画质档才允许牺牲帧级优化换速度。
    fast, _ = export_codec.encoder_args(
        4_000_000, codec="hevc", rate_control="bitrate", quality=38,
        performance="max", engine=export_codec.ENGINE_HARDWARE, features=CAPS, hw=True,
    )
    assert fast[fast.index("-prio_speed") + 1] == "1"


def test_compatibility_switch_omits_unsupported_flags() -> None:
    args, _ = export_codec.encoder_args(
        0, codec="h264", rate_control="quality", quality=38,
        engine=export_codec.ENGINE_HARDWARE,
        features={"spatial_aq": False, "cabac": False, "main10": False},
        hw=True,
    )
    assert "-spatial_aq" not in args and "-coder" not in args


def test_software_engine_never_emits_hardware_flags() -> None:
    software = export_codec.encoder_args(
        0, codec="h264", rate_control="quality", quality=58,
        engine=export_codec.ENGINE_SOFTWARE, features=CAPS,
    )
    assert len(software) == 1
    args = software[0]
    assert args[args.index("-c:v") + 1] == "libx264"
    assert args[args.index("-preset") + 1] == "medium"
    assert "-q:v" not in args


def test_10bit_is_reserved_for_hdr_passthrough() -> None:
    """W5-1 实测同 q 下 main10 体积 +40~75%，所以 SDR 一律 8-bit。"""
    assert export_codec.use_10bit("hevc", rate_control="quality", quality=58) is False
    assert export_codec.use_10bit("hevc", rate_control="quality", quality=95) is False
    assert export_codec.use_10bit("h264", keep_10bit_hdr=True) is False
    assert export_codec.use_10bit("hevc", keep_10bit_hdr=True) is True


# --------------------------------------------------------------- ABR 防呆


def test_bpp_floor_is_reachable_and_codec_aware() -> None:
    assert export_codec.bitrate_bpp(3500, 1920, 1080, 30) == pytest.approx(0.0563, abs=0.001)
    assert export_codec.bitrate_bpp(3500, 1920, 1080, 30) >= export_codec.bpp_floor("h264")
    assert export_codec.bitrate_bpp(3500, 1920, 1080, 30) > export_codec.bpp_floor("hevc")
    assert export_codec.bpp_floor("hevc") < export_codec.bpp_floor("h264")


def test_safe_window_brackets_the_floor_and_source() -> None:
    low, high = export_codec.safe_bitrate_window(1920, 1080, 30, codec="h264", source_bitrate=0)
    assert 3000 <= low <= 3600
    assert high > low
    low2, high2 = export_codec.safe_bitrate_window(
        1920, 1080, 30, codec="h264", source_bitrate=10_000_000
    )
    assert low2 == low
    assert high2 == 15_000  # 原片 1.5 倍


def test_bitrate_health_flags_low_and_high() -> None:
    health = export_codec.bitrate_health
    assert health(800, 1920, 1080, 30, codec="h264", source_bitrate=10_000_000) == "low"
    assert health(6000, 1920, 1080, 30, codec="h264", source_bitrate=10_000_000) == "ok"
    assert health(20_000, 1920, 1080, 30, codec="h264", source_bitrate=10_000_000) == "high"
    # H.265 的糊块门槛更低：同一个码率在 H.264 是 low、在 H.265 可能刚好 ok。
    assert health(2600, 1920, 1080, 30, codec="h264", source_bitrate=10_000_000) == "low"
    assert health(2600, 1920, 1080, 30, codec="hevc", source_bitrate=10_000_000) == "ok"


def test_bitrate_hint_text_is_actionable() -> None:
    low, high = export_codec.safe_bitrate_window(1920, 1080, 30)
    text = export_codec.bitrate_hint("low", low, high)
    assert "码率过低" in text and "Mbps" in text
    assert "清晰度" in export_codec.bitrate_hint("high", low, high)
    assert export_codec.bitrate_hint("ok", low, high) == ""


# --------------------------------------------------------------- 性能与标签


def test_performance_budget_only_moves_threads_and_nice() -> None:
    quiet = export_codec.performance_budget("quiet")
    balanced = export_codec.performance_budget("balanced")
    maximum = export_codec.performance_budget("max")
    assert quiet[0] == 2 and quiet[1] == 10
    assert balanced[0] >= 2 and 0 < balanced[1] < quiet[1]
    assert maximum == (0, 0)


def test_encoder_label_tells_the_truth() -> None:
    assert export_codec.encoder_label(
        "hevc", "hardware", "quality", 58, spatial_aq=True
    ) == "H.265 硬编 · VT CQ 76 + 空间 AQ"
    assert export_codec.encoder_label(
        "h264", "software", "quality", 38
    ) == "H.264 软编 · CRF 21.5"
    assert export_codec.encoder_label(
        "h264", "hardware", "bitrate", 38, bitrate_kbps=8000, spatial_aq=True
    ) == "H.264 硬编 · ABR 8.0 Mbps + 空间 AQ"


def test_compute_video_bitrate_accepts_legacy_and_new_presets() -> None:
    new = export_codec.compute_video_bitrate(1920, 1080, "standard", codec="h264", fps=30)
    legacy = export_codec.compute_video_bitrate(1920, 1080, "balanced", codec="h264", fps=30)
    assert new == legacy
    with pytest.raises(KeyError):
        export_codec.tier_of("turbo")


def test_hdr_tonemap_filter_appends_sidedata_delete_when_supported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from core import export_compose

    # zscale + tonemap 分支：支持 sidedata 时追加清理，不支持时降级
    monkeypatch.setattr(
        export_compose, "ffmpeg_has_filter",
        lambda name, binary=None: name in {"zscale", "tonemap", "sidedata"},
    )
    chain_z = export_compose.hdr_tonemap_filter()
    assert "tonemap=tonemap=hable" in chain_z
    assert chain_z.endswith(",sidedata=mode=delete")

    monkeypatch.setattr(
        export_compose, "ffmpeg_has_filter",
        lambda name, binary=None: name in {"zscale", "tonemap"},
    )
    chain_z_no_sd = export_compose.hdr_tonemap_filter()
    assert "tonemap=tonemap=hable" in chain_z_no_sd
    assert "sidedata" not in chain_z_no_sd

    # colorspace 回退分支：同样按 sidedata 能力探测决定是否追加
    monkeypatch.setattr(
        export_compose, "ffmpeg_has_filter",
        lambda name, binary=None: name in {"colorspace", "sidedata"},
    )
    chain_c = export_compose.hdr_tonemap_filter()
    assert chain_c.startswith("colorspace=all=bt709")
    assert chain_c.endswith(",sidedata=mode=delete")

    monkeypatch.setattr(
        export_compose, "ffmpeg_has_filter",
        lambda name, binary=None: name == "colorspace",
    )
    chain_c_no_sd = export_compose.hdr_tonemap_filter()
    assert chain_c_no_sd.startswith("colorspace=all=bt709")
    assert "sidedata" not in chain_c_no_sd
