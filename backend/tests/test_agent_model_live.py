"""Opt-in live-model checks using a real model service and public notice."""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, cast
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict

from backend.config import Settings
from backend.main import create_app
from backend.runtime_config import RuntimeConfig

SOURCE_URL = "https://cl.fzu.edu.cn/info/1072/19700.htm"
SHORT_TIMEOUT_SECONDS = 0.001


@dataclass(frozen=True)
class LiveRecoveryEnvironment:
    settings: Settings = field(repr=False)


@pytest.fixture()
def live_environment(
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
) -> LiveRecoveryEnvironment:
    if os.environ.get("OFFERPILOT_MODEL_LIVE_RECOVERY") != "1":
        pytest.skip(
            "set OFFERPILOT_MODEL_LIVE_RECOVERY=1 for real model recovery checks"
        )

    names = ("OFFERPILOT_TEST_DATABASE_URL", "OFFERPILOT_TEST_ADMIN_DATABASE_URL")
    if any(not os.environ.get(name, "").strip() for name in names):
        pytest.fail("real recovery checks require both dedicated test database URLs")
    urls = cast(tuple[str, str], request.getfixturevalue("database_urls"))
    connection_info = [conninfo_to_dict(url) for url in urls]
    for info in connection_info:
        database_name = info.get("dbname")
        if not isinstance(database_name, str) or not database_name.endswith("_test"):
            pytest.fail("recovery checks require a database name ending in _test")
    if any(
        connection_info[0].get(key) != connection_info[1].get(key)
        for key in ("host", "port", "dbname")
    ):
        pytest.fail(
            "application and administrator URLs must target the same test database"
        )

    monkeypatch.setenv("OFFERPILOT_DATABASE_URL", urls[0])
    base = Settings.from_env()
    config_path = Path(base.config_file) if base.config_file else None
    effective = RuntimeConfig(base, config_path).current()
    if not all(
        value.strip()
        for value in (
            effective.model_api_url,
            effective.model_api_key,
            effective.model_name,
        )
    ):
        pytest.fail("configure a real model URL, model name and API key locally")
    if effective.model_timeout_seconds <= SHORT_TIMEOUT_SECONDS:
        pytest.fail("normal model timeout must exceed the short failure timeout")
    return LiveRecoveryEnvironment(
        replace(effective, database_url=urls[0], config_file=None, cookie_secure=False)
    )


@pytest.fixture()
def live_admin(
    live_environment: LiveRecoveryEnvironment,
    request: pytest.FixtureRequest,
) -> psycopg.Connection:
    # Validate the opt-in and database targets before the shared cleanup fixture runs.
    return cast(psycopg.Connection, request.getfixturevalue("admin"))


def _post_run(client: TestClient, matter_id: str, operation_id: str) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/matters/{matter_id}/agent-runs",
        json={
            "source_urls": [SOURCE_URL],
            "publisher": "福州大学材料科学与工程学院",
            "scope": "2027届推免接收",
            "operation_id": operation_id,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["run"]


def _read_plans(client: TestClient, matter_id: str) -> list[dict[str, Any]]:
    response = client.get(f"/api/v1/matters/{matter_id}/candidate-plans")
    assert response.status_code == 200, response.text
    return response.json()["plans"]


def _assert_no_tasks(client: TestClient, matter_id: str) -> None:
    response = client.get(f"/api/v1/matters/{matter_id}/tasks")
    assert response.status_code == 200, response.text
    assert response.json()["tasks"] == []


@pytest.mark.parametrize(
    "restart_before_retry", [False, True], ids=["same-process", "new-app"]
)
def test_live_model_timeout_then_same_operation_recovers(
    live_environment: LiveRecoveryEnvironment,
    live_admin: psycopg.Connection,
    request: pytest.FixtureRequest,
    tmp_path: Path,
    restart_before_retry: bool,
) -> None:
    login = cast(Callable[[TestClient], None], request.getfixturevalue("login"))
    runtime_file = tmp_path / "recovery.yaml"
    runtime_file.write_text(
        f"model:\n  timeout_seconds: {SHORT_TIMEOUT_SECONDS}\n", encoding="utf-8"
    )
    settings = replace(live_environment.settings, config_file=str(runtime_file))
    app = create_app(settings)
    operation_id = "live-timeout-recovery"

    with ExitStack() as stack:
        client = stack.enter_context(
            TestClient(app, headers={"Origin": "http://testserver"})
        )
        login(client)
        created = client.post(
            "/api/v1/matters",
            json={
                "goal": "分析福州大学材料科学与工程学院2027届推免接收通知，提取条件、材料及期限",
                "scope_year": 2027,
                "scope_attrs": {"school": "福州大学", "college": "材料科学与工程学院"},
            },
        )
        assert created.status_code == 201, created.text
        matter_id = created.json()["matter"]["id"]
        consent = client.put("/api/v1/model-fact-access", json={"enabled": True})
        assert consent.status_code == 200, consent.text
        failed = _post_run(client, matter_id, operation_id)
        assert failed["status"] == "失败", failed["error"]
        assert failed["error"]["code"] == "TIMEOUT", failed["error"]
        assert any(
            record["tool_name"] == "fetch_official_sources" and record["succeeded"]
            for record in failed["execution_records"]
        )
        assert failed["persisted_plan_id"] is None
        assert failed["persisted_requirement_ids"] == []
        assert failed["written_tasks"] == []
        assert _read_plans(client, matter_id) == []
        _assert_no_tasks(client, matter_id)
        count = live_admin.execute(
            "SELECT count(*) FROM core.candidate_plan WHERE matter_id = %s",
            (matter_id,),
        ).fetchone()
        assert count is not None and count[0] == 0

        app.state.runtime_config.update(
            {
                "model": {
                    "timeout_seconds": live_environment.settings.model_timeout_seconds
                }
            }
        )
        if restart_before_retry:
            stack.close()
            app = create_app(settings)
            client = stack.enter_context(
                TestClient(app, headers={"Origin": "http://testserver"})
            )
            login(client)

        recovered = _post_run(client, matter_id, operation_id)
        assert recovered["run_id"] != failed["run_id"]
        assert recovered["status"] == "等待确认", recovered["error"]
        assert recovered["error"] is None
        assert recovered["persisted_requirement_ids"]
        assert recovered["persisted_plan_id"] is not None
        assert recovered["written_tasks"] == []
        assert all(record["succeeded"] for record in recovered["execution_records"])
        plan_id = recovered["persisted_plan_id"]
        plan_response = client.get(f"/api/v1/candidate-plans/{plan_id}")
        assert plan_response.status_code == 200, plan_response.text
        plan = plan_response.json()["plan"]
        assert plan["status"] == "pending"
        assert plan["items"]
        assert all(item["sources"] for item in plan["items"])
        assert len(_read_plans(client, matter_id)) == 1

        replayed = _post_run(client, matter_id, operation_id)
        assert replayed["run_id"] == recovered["run_id"]
        assert replayed["persisted_plan_id"] == plan_id
        assert len(_read_plans(client, matter_id)) == 1
        previous = client.get(f"/api/v1/agent-runs/{failed['run_id']}")
        assert previous.status_code == 200, previous.text
        assert previous.json()["run"]["status"] == "失败"
        assert previous.json()["run"]["error"]["code"] == "TIMEOUT"
        _assert_no_tasks(client, matter_id)


RANKING_SOURCE_URL = "https://cl.fzu.edu.cn/info/1072/19661.htm"


@dataclass(frozen=True)
class RankingPhase:
    percentile: int
    run: dict[str, Any]
    plan: dict[str, Any]
    stored_requirements: list[dict[str, Any]]


def _ranking_evaluation(run: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    ranking = [
        requirement
        for requirement in run["extracted_requirements"]
        if requirement["field_key"] == "gpa.rank"
        and requirement["rule_kind"] == "any_of"
        and requirement["rule_parameters"].get("paths")
    ]
    assert ranking, "expected a composite ranking requirement"
    requirement = max(
        ranking, key=lambda item: len(item["rule_parameters"].get("paths", []))
    )
    parameters = requirement["rule_parameters"]
    paths = parameters["paths"]
    assert len(paths) == 2, "GR-01 requires exactly two official alternatives"
    for path in paths:
        checks = path.get("checks", [])
        assert len(checks) == 2, path
        assert all(
            isinstance(check.get("value"), (int, float))
            and not isinstance(check.get("value"), bool)
            for check in checks
        ), path
    for rank_limit, repeat_limit in ((35, 0), (20, 1)):
        expected_checks = (
            {"fact": "gpa.rank", "operator": "<=", "value": rank_limit},
            {
                "fact": "makeup_or_repeat_courses",
                "operator": "<=",
                "value": repeat_limit,
            },
        )
        assert any(
            all(check in path["checks"] for check in expected_checks) for path in paths
        ), (
            f"GR-01 is missing the {rank_limit}% / {repeat_limit}-course alternative: {paths}"
        )
    prerequisites = parameters.get("all_required", [])
    assert prerequisites, "the composite rule must retain its prerequisites"
    prerequisite_keys: list[str] = []
    for check in prerequisites:
        fact_key = check.get("fact")
        assert isinstance(fact_key, str) and fact_key.strip(), check
        assert fact_key in requirement["required_fact_keys"], check
        assert fact_key not in {"gpa.rank", "makeup_or_repeat_courses"}, check
        assert check.get("operator") == "==" and check.get("value") is True, check
        prerequisite_keys.append(fact_key)
    evaluation = next(
        evaluation
        for evaluation in run["evaluations"]
        if evaluation["requirement_id"] == requirement["requirement_id"]
    )
    return evaluation, prerequisite_keys


def _assert_saved_rank_not_missing(
    run: dict[str, Any], plan: dict[str, Any], saved_requirements: list[dict[str, Any]]
) -> None:
    for evaluation in run["evaluations"]:
        assert "gpa.rank" not in evaluation["missing_fields"], evaluation
    descriptions = [evaluation["reason"] for evaluation in run["evaluations"]]
    descriptions.extend(gap["description"] for gap in run["gaps"])
    requirements = list(saved_requirements)
    requirements.extend(
        item["requirement"] for item in plan["items"] if item.get("requirement")
    )
    for requirement in requirements:
        self_check = requirement.get("self_check") or {}
        assert "gpa.rank" not in self_check.get("missing_fields", []), self_check
        descriptions.append(self_check.get("reason", ""))
        descriptions.extend(gap["description"] for gap in self_check.get("gaps", []))
    missing_rank = re.compile(
        r"(?:未提供|缺少|尚缺|待补充)[^。；\n]{0,80}"
        r"(?:学业综合成绩排名|学业排名|专业排名|排名百分位|排名百分比|gpa\.rank)"
    )
    assert not any(missing_rank.search(text) for text in descriptions), (
        "saved ranking is still described as missing",
        [text for text in descriptions if missing_rank.search(text)],
    )


def _record_check(
    checks: list[dict[str, Any]], name: str, check: Callable[[], None]
) -> None:
    try:
        check()
    except AssertionError as exc:
        checks.append({"check": name, "passed": False, "detail": str(exc)})
    else:
        checks.append({"check": name, "passed": True})


def _check_conclusion(
    percentile: int,
    evaluation: dict[str, Any] | None,
    prerequisite_keys: list[str],
    saved_ranking: list[dict[str, Any]],
    self_check: dict[str, Any],
    conclusion_error: AssertionError | None,
) -> None:
    if conclusion_error is not None:
        raise conclusion_error
    assert evaluation is not None
    if percentile == 10:
        assert evaluation["status"] == "待补充信息", evaluation
        assert "makeup_or_repeat_courses" in evaluation["missing_fields"]
        assert set(evaluation["missing_fields"]) == {
            *prerequisite_keys,
            "makeup_or_repeat_courses",
        }, evaluation
    else:
        assert evaluation["status"] == "按现有信息不符合", evaluation
        assert evaluation["missing_fields"] == [], evaluation
    assert len(saved_ranking) == 1, saved_ranking
    expected_conclusion = "missing_info" if percentile == 10 else "not_matched"
    assert self_check["conclusion"] == expected_conclusion, self_check
    assert all(
        gap.get("gap_type") != "ambiguous_clause" for gap in self_check.get("gaps", [])
    ), self_check


def test_live_model_ranking_change_preserves_current_facts_and_stales_old_plan(
    live_environment: LiveRecoveryEnvironment,
    live_admin: psycopg.Connection,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    """Exercise P0-06 with real source/model responses and persisted fact versions."""
    repository = Path(__file__).resolve().parents[2]
    assert not tmp_path.resolve().is_relative_to(repository), (
        "keep live response evidence outside the repository"
    )
    revision = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repository,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    settings = live_environment.settings
    report: dict[str, Any] = {
        "revision": revision,
        "started_at": datetime.now(UTC).isoformat(),
        "source_url": RANKING_SOURCE_URL,
        "configuration": {
            "provider": settings.model_provider,
            "model": settings.model_name,
            "timeout_seconds": settings.model_timeout_seconds,
            "type": "YAML + environment"
            if os.getenv("OFFERPILOT_CONFIG_FILE")
            else "environment",
        },
        "test_data": "dedicated test account; ranking 10/100 then 40/100",
        "responses": [],
        "ranking_requirements": [],
        "passed": False,
    }
    evidence_path = tmp_path / "p0-06-ranking-live.json"
    login = cast(Callable[[TestClient], None], request.getfixturevalue("login"))
    app = create_app(settings)
    try:
        with TestClient(app, headers={"Origin": "http://testserver"}) as client:
            login(client)

            def capture(
                label: str,
                method: str,
                url: str,
                *,
                payload: dict[str, Any] | None = None,
                headers: dict[str, str] | None = None,
                expected_status: int = 200,
            ) -> dict[str, Any]:
                started = time.perf_counter()
                response = client.request(method, url, json=payload, headers=headers)
                try:
                    body = response.json()
                except ValueError:
                    body = {"unparsed_response_text": response.text}
                report["responses"].append(
                    {
                        "label": label,
                        "status_code": response.status_code,
                        "elapsed_seconds": round(time.perf_counter() - started, 3),
                        "body": body,
                    }
                )
                assert response.status_code == expected_status, (label, body)
                assert isinstance(body, dict), (label, body)
                assert "unparsed_response_text" not in body, (label, body)
                return body

            matter = capture(
                "create_matter",
                "POST",
                "/api/v1/matters",
                payload={
                    "goal": "核对福州大学材料科学与工程学院2027届校内推免推荐条件，重点检查学业排名、补考重修及学分要求",
                    "type_code": "pre_recommend",
                    "scope_year": 2027,
                    "scope_attrs": {
                        "school": "福州大学",
                        "college": "材料科学与工程学院",
                        "batch": "2027届",
                    },
                },
                expected_status=201,
            )["matter"]
            matter_id = matter["id"]
            capture(
                "enable_test_fact_access",
                "PUT",
                "/api/v1/model-fact-access",
                payload={"enabled": True},
            )
            first_fact = capture(
                "rank_10_saved",
                "POST",
                "/api/v1/facts",
                payload={
                    "category": "academic",
                    "fact_key": "gpa.rank",
                    "value": {"position": 10, "cohort_size": 100},
                },
                expected_status=201,
            )["fact"]
            assert first_fact["version_no"] == 1
            phases: list[RankingPhase] = []
            version_probe_id: str | None = None
            for percentile in (10, 40):
                if percentile == 40:
                    changed = capture(
                        "rank_40_saved",
                        "PUT",
                        f"/api/v1/facts/{first_fact['fact_id']}",
                        payload={
                            "category": "academic",
                            "fact_key": "gpa.rank",
                            "value": {"position": 40, "cohort_size": 100},
                        },
                    )
                    assert changed["fact"]["version_no"] == 2
                    affected = {entry["plan_id"] for entry in changed["affected_plans"]}
                    assert phases[0].run["persisted_plan_id"] in affected
                    assert version_probe_id is not None and version_probe_id in affected
                    probe = capture(
                        "no_deadline_probe_stale",
                        "GET",
                        f"/api/v1/candidate-plans/{version_probe_id}",
                    )["plan"]
                    assert probe["basis_status"] == "stale"
                    assert all(
                        item["official_deadline_at"] is None
                        and item["official_deadline_date"] is None
                        for item in probe["items"]
                    )
                    version_block = capture(
                        "no_deadline_probe_confirmation",
                        "POST",
                        f"/api/v1/candidate-plans/{version_probe_id}/confirm",
                        headers={"Idempotency-Key": str(uuid4())},
                        expected_status=409,
                    )
                    assert version_block["error"]["code"] == "basis_changed", (
                        version_block
                    )
                    assert any(
                        entry["fact_key"] == "gpa.rank"
                        for entry in version_block["error"]["details"]["stale_facts"]
                    )
                fact = capture(
                    f"rank_{percentile}_readback",
                    "GET",
                    f"/api/v1/facts/{first_fact['fact_id']}",
                )["fact"]
                assert fact["value"]["percentile"] == percentile
                run = capture(
                    f"rank_{percentile}_run",
                    "POST",
                    f"/api/v1/matters/{matter_id}/agent-runs",
                    payload={
                        "source_urls": [RANKING_SOURCE_URL],
                        "publisher": "福州大学材料科学与工程学院",
                        "scope": "2027届材料科学与工程学院普通校内推免推荐",
                        "operation_id": str(uuid4()),
                        "expected_fact_access_mode": "standing",
                    },
                )["run"]
                assert run["status"] == "等待确认", run["error"]
                assert run["error"] is None
                assert run["persisted_plan_id"] is not None
                plan = capture(
                    f"rank_{percentile}_plan",
                    "GET",
                    f"/api/v1/candidate-plans/{run['persisted_plan_id']}",
                )["plan"]
                assert plan["items"]
                assert all(item["sources"] for item in plan["items"])
                restored = capture(
                    f"rank_{percentile}_run_readback",
                    "GET",
                    f"/api/v1/agent-runs/{run['run_id']}",
                )["run"]
                assert restored["evaluations"] == run["evaluations"]
                assert restored["gaps"] == run["gaps"]
                sources = capture(
                    f"rank_{percentile}_sources_readback",
                    "GET",
                    f"/api/v1/matters/{matter_id}/sources",
                )["sources"]
                saved = [
                    requirement
                    for source in sources
                    for snapshot in source["snapshots"]
                    for requirement in snapshot["requirements"]
                    if requirement["id"] in run["persisted_requirement_ids"]
                ]
                assert {requirement["id"] for requirement in saved} == set(
                    run["persisted_requirement_ids"]
                )
                if percentile == 10:
                    eligible_items = [
                        item
                        for item in plan["items"]
                        if (item.get("requirement") or {}).get("field_key")
                        == "gpa.rank"
                        and item["official_deadline_at"] is None
                        and item["official_deadline_date"] is None
                        and not item["depends_on_item_ids"]
                    ]
                    assert eligible_items, (
                        "need a real independent ranking item with no official deadline for isolated version verification"
                    )
                    item = eligible_items[0]
                    probe_item = {
                        key: item[key]
                        for key in (
                            "title",
                            "detail",
                            "obligation_nature",
                            "official_deadline_date",
                            "official_deadline_at",
                            "suggested_date",
                            "evidence_required",
                            "requirement_id",
                        )
                    }
                    probe_item.update(
                        {
                            "client_item_id": "rank-version-probe",
                            "depends_on": [],
                            "sources": [
                                {
                                    key: citation[key]
                                    for key in (
                                        "source_id",
                                        "snapshot_id",
                                        "locator_kind",
                                        "locator",
                                        "quote",
                                    )
                                }
                                for citation in item["sources"]
                            ],
                        }
                    )
                    probe = capture(
                        "create_no_deadline_version_probe",
                        "POST",
                        f"/api/v1/matters/{matter_id}/candidate-plans",
                        payload={
                            "items": [probe_item],
                            "referenced_fact_keys": ["gpa.rank"],
                        },
                        expected_status=201,
                    )["plan"]
                    assert (
                        probe["basis_status"] == "current"
                        and probe["stale_facts"] == []
                    )
                    version_probe_id = probe["id"]
                phases.append(
                    RankingPhase(
                        percentile=percentile,
                        run=run,
                        plan=plan,
                        stored_requirements=saved,
                    )
                )

            old_id = phases[0].run["persisted_plan_id"]
            old = capture(
                "old_plan_after_rank_change", "GET", f"/api/v1/candidate-plans/{old_id}"
            )["plan"]
            assert old["basis_status"] == "stale"
            assert any(fact["fact_key"] == "gpa.rank" for fact in old["stale_facts"])
            blocked = capture(
                "old_plan_confirmation",
                "POST",
                f"/api/v1/candidate-plans/{old_id}/confirm",
                headers={"Idempotency-Key": str(uuid4())},
                expected_status=409,
            )
            confirmation_error = blocked["error"]
            if confirmation_error["code"] == "official_deadline_passed":
                expired_item = next(
                    item
                    for item in old["items"]
                    if item["id"] == confirmation_error["details"]["plan_item_id"]
                )
                deadline_at = expired_item["official_deadline_at"]
                if deadline_at is not None:
                    assert datetime.fromisoformat(deadline_at) < datetime.now(UTC)
                else:
                    assert expired_item["official_deadline_date"] is not None
                    assert (
                        expired_item["official_deadline_date"]
                        < datetime.now(ZoneInfo(settings.timezone)).date().isoformat()
                    )
            else:
                assert confirmation_error["code"] == "basis_changed", blocked
            tasks = capture(
                "tasks_after_blocked_confirmation",
                "GET",
                f"/api/v1/matters/{matter_id}/tasks",
            )
            assert tasks["tasks"] == []
            current = capture(
                "latest_candidates",
                "GET",
                f"/api/v1/matters/{matter_id}/candidate-plans",
            )["plans"]
            assert current[0]["id"] == phases[1].run["persisted_plan_id"]
            assert current[0]["basis_status"] == "current"
            assert current[0]["stale_facts"] == []
            report["basis_status"] = {
                "old_plan": {
                    "plan_id": old_id,
                    "basis_status": old["basis_status"],
                    "stale_facts": old["stale_facts"],
                },
                "current_plan": {
                    "plan_id": current[0]["id"],
                    "basis_status": current[0]["basis_status"],
                    "stale_facts": current[0]["stale_facts"],
                },
            }

            checks: list[dict[str, Any]] = []
            for phase in phases:
                percentile = phase.percentile
                run = phase.run
                plan = phase.plan
                saved_ranking = [
                    requirement
                    for requirement in phase.stored_requirements
                    if requirement["field_key"] == "gpa.rank"
                ]
                try:
                    evaluation, prerequisite_keys = _ranking_evaluation(run)
                except AssertionError as exc:
                    evaluation = None
                    prerequisite_keys = []
                    conclusion_error: AssertionError | None = exc
                else:
                    conclusion_error = None
                self_check = (
                    saved_ranking[0]["self_check"] if len(saved_ranking) == 1 else {}
                )
                report["ranking_requirements"].append(
                    {
                        "percentile": percentile,
                        "evaluation": evaluation,
                        "saved_requirement": saved_ranking[0]
                        if len(saved_ranking) == 1
                        else saved_ranking,
                        "run_gaps": run["gaps"],
                        "saved_self_check_gaps": self_check.get("gaps", []),
                    }
                )

                _record_check(
                    checks,
                    f"rank_{percentile}_conclusion",
                    partial(
                        _check_conclusion,
                        percentile,
                        evaluation,
                        prerequisite_keys,
                        saved_ranking,
                        self_check,
                        conclusion_error,
                    ),
                )
                _record_check(
                    checks,
                    f"rank_{percentile}_missing_fields",
                    partial(
                        _assert_saved_rank_not_missing,
                        run,
                        plan,
                        phase.stored_requirements,
                    ),
                )
            report["checks"] = checks
            failures = [check for check in checks if not check["passed"]]
            assert not failures, failures
            report["passed"] = True
    finally:
        report["finished_at"] = datetime.now(UTC).isoformat()
        serialized = json.dumps(report, ensure_ascii=False, indent=2)
        for secret in (settings.model_api_key, settings.database_url):
            if secret:
                serialized = serialized.replace(secret, "[REDACTED]")
        evidence_path.write_text(serialized + "\n", encoding="utf-8")
        print(f"P0-06 live evidence: {evidence_path}")
