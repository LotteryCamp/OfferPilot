"""Integration tests for Redis-backed discovery jobs."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import psycopg
import pytest
from redis import Redis
from rq import Queue, SimpleWorker

from backend.errors import ApiError
from backend.jobs import discovery as discovery_jobs
from backend.jobs import queue as queue_jobs
from backend.jobs import runtime as worker_runtime

USER_ID = UUID("00000000-0000-7000-8000-000000000001")
WORKSPACE_ID = UUID("00000000-0000-7000-8000-000000000002")


@pytest.fixture()
def redis_url() -> str:
    url = os.environ.get("OFFERPILOT_TEST_REDIS_URL")
    if not url:
        pytest.skip("set OFFERPILOT_TEST_REDIS_URL to run queue tests")
    return url


@pytest.fixture()
def redis_client(redis_url: str):
    client = Redis.from_url(redis_url, socket_connect_timeout=1, socket_timeout=5)
    client.ping()
    client.flushdb()
    try:
        yield client
    finally:
        client.flushdb()
        client.close()


@pytest.fixture()
def worker_context(monkeypatch, database_urls: tuple[str, str], redis_url: str):
    app_url, _ = database_urls
    monkeypatch.setenv("OFFERPILOT_DATABASE_URL", app_url)
    monkeypatch.setenv("OFFERPILOT_REDIS_URL", redis_url)
    monkeypatch.delenv("OFFERPILOT_CONFIG_FILE", raising=False)
    monkeypatch.setattr(worker_runtime, "_context", None)
    yield
    context = worker_runtime._context
    if context is not None:
        context.engine.dispose()
    monkeypatch.setattr(worker_runtime, "_context", None)


def _insert_matter(admin: psycopg.Connection, *, patrol_enabled: bool) -> UUID:
    matter_id = uuid4()
    inserted = admin.execute(
        """
        INSERT INTO core.matter
            (id, workspace_id, type_code, template_version_id, goal, status,
             scope_year, scope_attrs, patrol_enabled)
        SELECT %s, %s, 'pre_recommend', template_version.id, '来源巡检事项',
               'draft', 2027, '{"school": "福州大学"}'::jsonb, %s
        FROM core.template_version
        WHERE type_code = 'pre_recommend' AND status = 'published'
        ORDER BY published_at DESC
        LIMIT 1
        RETURNING id
        """,
        (matter_id, WORKSPACE_ID, patrol_enabled),
    )
    assert inserted.fetchone() is not None
    return matter_id


def test_enqueue_discovery_records_job(redis_url: str, redis_client: Redis) -> None:
    run_id, user_id, workspace_id = uuid4(), uuid4(), uuid4()

    queue_jobs.enqueue_discovery(run_id, user_id, workspace_id, redis_url=redis_url)

    queue = Queue(queue_jobs.DISCOVERY_QUEUE, connection=redis_client)
    assert queue.count == 1
    job = queue.jobs[0]
    assert job.func_name == "backend.jobs.discovery.run_discovery_job"
    assert job.args == (str(run_id), str(user_id), str(workspace_id))
    assert job.timeout == queue_jobs.DISCOVERY_JOB_TIMEOUT
    assert job.retries_left == 3
    assert job.retry_intervals == [60, 300, 900]


def test_enqueue_refresh_records_job(redis_url: str, redis_client: Redis) -> None:
    queue_jobs.enqueue_refresh(redis_url=redis_url)

    queue = Queue(queue_jobs.REFRESH_QUEUE, connection=redis_client)
    assert queue.count == 1
    job = queue.jobs[0]
    assert job.func_name == "backend.jobs.discovery.run_refresh_job"
    assert job.args == ()
    assert job.timeout == queue_jobs.REFRESH_JOB_TIMEOUT


def test_schedule_patrol_tick_registers_next_run(
    redis_url: str, redis_client: Redis
) -> None:
    before = datetime.now(UTC)

    queue_jobs.schedule_patrol_tick(redis_url=redis_url, tick_seconds=300)

    queue = Queue(queue_jobs.DISCOVERY_QUEUE, connection=redis_client)
    registry = queue.scheduled_job_registry
    job_ids = registry.get_job_ids()
    assert len(job_ids) == 1
    job_id = job_ids[0]
    assert job_id.startswith(queue_jobs.PATROL_JOB_ID_PREFIX)
    job = queue.fetch_job(job_id)
    assert job is not None
    assert job.func_name == "backend.jobs.discovery.run_patrol_tick"
    assert job.timeout == queue_jobs.DISCOVERY_JOB_TIMEOUT
    scheduled = registry.get_scheduled_time(job_id)
    assert timedelta(seconds=290) <= scheduled - before <= timedelta(seconds=310)


def test_enqueue_discovery_reports_unavailable_queue() -> None:
    with pytest.raises(ApiError) as error:
        queue_jobs.enqueue_discovery(
            uuid4(), uuid4(), uuid4(), redis_url="redis://127.0.0.1:1/0"
        )

    assert error.value.status_code == 503
    assert error.value.code == "discovery_queue_unavailable"


def test_worker_patrol_tick_queues_discovery_and_refresh(
    admin: psycopg.Connection,
    redis_client: Redis,
    worker_context,
) -> None:
    matter_id = _insert_matter(admin, patrol_enabled=True)
    queue = Queue(queue_jobs.DISCOVERY_QUEUE, connection=redis_client)
    job = queue.enqueue(
        "backend.jobs.discovery.run_patrol_tick",
        job_timeout=queue_jobs.DISCOVERY_JOB_TIMEOUT,
    )

    SimpleWorker([queue], connection=redis_client).work(burst=True, max_jobs=1)

    job.refresh()
    assert job.is_finished
    assert job.return_value() == {
        "discovery_runs": 1,
        "official_index": "not_configured",
    }

    discovery_queue = Queue(queue_jobs.DISCOVERY_QUEUE, connection=redis_client)
    assert discovery_queue.count == 1
    queued_job = discovery_queue.jobs[0]
    assert queued_job.func_name == "backend.jobs.discovery.run_discovery_job"
    run_id = UUID(queued_job.args[0])

    refresh_queue = Queue(queue_jobs.REFRESH_QUEUE, connection=redis_client)
    assert refresh_queue.count == 1
    assert len(queue.scheduled_job_registry.get_job_ids()) == 1

    row = admin.execute(
        "SELECT status, trigger, matter_id FROM core.retrieval_run WHERE id = %s",
        (run_id,),
    ).fetchone()
    assert row == ("queued", "patrol", matter_id)


def test_patrol_tick_lock_skips_concurrent_run(
    redis_client: Redis, worker_context
) -> None:
    lock = redis_client.lock("offerpilot:patrol-tick", timeout=60)
    assert lock.acquire(blocking=False)
    try:
        assert discovery_jobs.run_patrol_tick() == {"skipped": "locked"}
    finally:
        lock.release()


def test_discovery_job_fails_inactive_account(
    admin: psycopg.Connection, worker_context
) -> None:
    matter_id = _insert_matter(admin, patrol_enabled=False)
    run_id = uuid4()
    admin.execute(
        """
        INSERT INTO core.retrieval_run
            (id, workspace_id, user_id, matter_id, trigger, status)
        VALUES (%s, %s, %s, %s, 'user', 'queued')
        """,
        (run_id, WORKSPACE_ID, USER_ID, matter_id),
    )
    admin.execute(
        "UPDATE core.app_user SET status = 'disabled' WHERE id = %s", (USER_ID,)
    )

    assert discovery_jobs.run_discovery_job(
        str(run_id), str(USER_ID), str(WORKSPACE_ID)
    ) == {"status": "failed"}

    row = admin.execute(
        "SELECT status, error FROM core.retrieval_run WHERE id = %s", (run_id,)
    ).fetchone()
    assert row is not None
    assert row[0] == "failed"
    assert row[1]["code"] == "account_inactive"
