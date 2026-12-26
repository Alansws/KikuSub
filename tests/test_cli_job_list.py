"""Tests for `kikusub job list` subcommand."""

from __future__ import annotations

from tools.kikusub.cmd_export import cmd_job
from tools.kikusub.kikusub import build_parser


class _FakeJobClient:
    def __init__(
        self,
        *,
        active: dict | None = None,
        slots: dict | None = None,
        background_jobs: list[dict] | None = None,
        active_local_batch: dict | None = None,
    ) -> None:
        self._active = active
        self._slots = slots or {}
        self._background_jobs = background_jobs or []
        self._active_local_batch = active_local_batch

    def get(self, path: str, timeout: int = 15) -> dict:
        if path == "/api/jobs":
            return {"active": self._active, "slots": self._slots}
        if path == "/api/workspace/status":
            return {
                "background_jobs": self._background_jobs,
                "active_local_batch": self._active_local_batch,
                "active_scope": None,
            }
        return {}


def test_job_list_parses_and_returns_empty() -> None:
    parser = build_parser()
    args = parser.parse_args(["job", "list", "--json"])
    assert args.job_action == "list"

    client = _FakeJobClient()
    res = cmd_job(client, args)  # type: ignore[arg-type]
    assert res["count"] == 0
    assert res["jobs"] == []
    assert res["active_job"] is None
    assert res["background_jobs"] == []
    assert res["active_local_batch"] is None


def test_job_list_dedupes_slots_active_and_background_and_strips_result() -> None:
    parser = build_parser()
    args = parser.parse_args(["job", "list", "--json"])

    active_job = {
        "id": "job_transcribe_1",
        "kind": "dual",
        "status": "running",
        "percent": 42,
        "result": {"cues": [{"text": "秘密台词"}]},
    }
    bg_job = {
        "id": "job_export_2",
        "kind": "export",
        "status": "running",
        "percent": 80,
        "result": {"cues": [{"text": "不该泄露"}]},
    }
    local_batch = {"id": "lb_1", "kind": "polish", "status": "running"}

    client = _FakeJobClient(
        active=active_job,
        slots={"asr": active_job, "export": None},
        background_jobs=[active_job, bg_job],
        active_local_batch=local_batch,
    )
    res = cmd_job(client, args)  # type: ignore[arg-type]
    assert res["count"] == 2
    assert [j["id"] for j in res["jobs"]] == ["job_transcribe_1", "job_export_2"]
    assert res["jobs"][0]["slot"] == "asr"
    assert "result" not in res["jobs"][0]
    assert "result" not in res["jobs"][1]
    assert "result" not in res["active_job"]
    assert res["active_local_batch"] == local_batch
