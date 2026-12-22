"""Step 1.2 单元测试：core/project_paths.py 与全 14 域 project_dir 路由。"""

from __future__ import annotations

import json
from pathlib import Path

from core import (
    ai_proposal,
    ai_structure,
    audit,
    chapters,
    glossary,
    handoff,
    project_paths,
    proxy,
    report,
    report_v2,
    reshape,
    review_bookmark,
    review_flags,
    sensitive,
    workspace_history,
    workspace_snapshot,
)


def test_all_14_domains_route_into_project_dir(tmp_path: Path) -> None:
    out = tmp_path / "outputs"
    out.mkdir()
    pdir = out / "projects" / "prj_112233445566"
    pdir.mkdir(parents=True)
    media = tmp_path / "dir_a" / "TRACK1.wav"
    media.parent.mkdir()
    media.write_bytes(b"audio-data")

    assert project_paths.workspace_json(pdir) == pdir / "workspace.json"
    assert workspace_snapshot.workspace_path(out, media, "k1", project_dir=pdir) == pdir / "workspace.json"

    assert workspace_history.history_path(out, media, "k1", project_dir=pdir) == pdir / "history.json"
    assert workspace_history.milestones_path(out, media, "k1", project_dir=pdir) == pdir / "milestones.json"

    assert audit.audit_state_path(media, project_dir=pdir) == pdir / "qa.json"
    assert report.missed_json_path(media, "_0_10", project_dir=pdir) == pdir / "missed.json"
    assert chapters.store_path(out, media, project_dir=pdir) == pdir / "chapters.json"
    assert review_bookmark.store_path(out, media, project_dir=pdir) == pdir / "bookmark.json"
    assert review_flags.store_path(out, media, project_dir=pdir) == pdir / "uncertain.json"
    assert handoff.store_path(out, media, project_dir=pdir) == pdir / "handoff.json"
    assert sensitive.store_path(out, media, project_dir=pdir) == pdir / "mode.json"
    assert report_v2.receipt_path(out, media, project_dir=pdir) == pdir / "report.json"
    assert proxy.monitor_path(media, out, project_dir=pdir) == pdir / "monitor.json"

    # Glossary: media scope goes into project_dir, series scope stays in glossary/
    assert glossary.store_path(out, media, scope="media", project_dir=pdir) == pdir / "glossary.json"
    series_path = glossary.store_path(out, media, scope="series", project_dir=pdir)
    assert series_path.parent == out / "glossary"
    assert series_path.name.startswith("series.")

    # Proposals
    assert ai_proposal.proposal_path(out, "TRACK1", "polish", project_dir=pdir) == pdir / "proposals" / "polish.json"
    assert ai_proposal.proposal_path(out, "TRACK1", "translate", "zh-Hans", project_dir=pdir) == pdir / "proposals" / "zh-Hans.translate.json"
    assert ai_structure.structure_path(out, "TRACK1", project_dir=pdir) == pdir / "proposals" / "structure.json"
    assert reshape.proposal_path(out, "TRACK1", project_dir=pdir) == pdir / "proposals" / "reshape.json"


def test_qa_and_report_skip_media_identity_check_in_project_dir(tmp_path: Path) -> None:
    out = tmp_path / "outputs"
    pdir = out / "projects" / "prj_aabbccddeeff"
    pdir.mkdir(parents=True)
    media_old = tmp_path / "old.wav"
    media_new = tmp_path / "renamed.wav"
    media_old.write_bytes(b"old-bytes")
    media_new.write_bytes(b"new-bytes-different-size")

    # 写入时绑定 media_old，模拟 O(1) Relink 后用 media_new 读取
    qa_payload = json.dumps({"items": [{"id": "q1"}], "media": "old.wav", "media_identity": "stale_id"})
    audit.write_audit_payload(media_old, qa_payload, project_dir=pdir)
    loaded_qa = json.loads(audit.load_audit_payload(media_new, project_dir=pdir))
    assert len(loaded_qa["items"]) == 1
    assert loaded_qa["items"][0]["id"] == "q1"

    receipt = report_v2.build_run_receipt(media_path=media_old, job_id="j1", primary_engine="whisper")
    report_v2.save_run_receipt(out, media_old, receipt, project_dir=pdir)
    loaded_receipt = report_v2.load_run_receipt(out, media_new, project_dir=pdir)
    assert loaded_receipt is not None
    assert loaded_receipt["job_id"] == "j1"
