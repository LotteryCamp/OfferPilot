"""Redis queue producers for discovery, refresh, and patrol tasks."""

from __future__ import annotations

import logging
from datetime import timedelta
from uuid import UUID, uuid4

from redis import Redis
from redis.exceptions import RedisError
from rq import Queue, Retry

from backend.errors import ApiError

logger = logging.getLogger(__name__)

DISCOVERY_QUEUE = "discovery"
REFRESH_QUEUE = "refresh"
PATROL_JOB_ID_PREFIX = "offerpilot-patrol-tick"
DISCOVERY_RETRY = Retry(max=3, interval=[60, 300, 900])
DISCOVERY_JOB_TIMEOUT = 600
REFRESH_JOB_TIMEOUT = 1800


def connection(redis_url: str) -> Redis:
    return Redis.from_url(redis_url, socket_connect_timeout=1, socket_timeout=5)


def enqueue_discovery(
    run_id: UUID,
    user_id: UUID,
    workspace_id: UUID,
    *,
    redis_url: str,
) -> None:
    try:
        queue = Queue(DISCOVERY_QUEUE, connection=connection(redis_url))
        queue.enqueue(
            "backend.jobs.discovery.run_discovery_job",
            str(run_id),
            str(user_id),
            str(workspace_id),
            job_timeout=DISCOVERY_JOB_TIMEOUT,
            retry=DISCOVERY_RETRY,
        )
    except RedisError as error:
        raise ApiError(
            503,
            "discovery_queue_unavailable",
            "来源发现队列暂时不可用",
            next_step="稍后重试；若持续失败请检查 Redis 服务",
        ) from error


def enqueue_refresh(*, redis_url: str) -> None:
    queue = Queue(REFRESH_QUEUE, connection=connection(redis_url))
    queue.enqueue(
        "backend.jobs.discovery.run_refresh_job",
        job_timeout=REFRESH_JOB_TIMEOUT,
    )


def schedule_patrol_tick(*, redis_url: str, tick_seconds: int) -> None:
    queue = Queue(DISCOVERY_QUEUE, connection=connection(redis_url))
    queue.enqueue_in(
        timedelta(seconds=max(1, tick_seconds)),
        "backend.jobs.discovery.run_patrol_tick",
        job_id=f"{PATROL_JOB_ID_PREFIX}-{uuid4()}",
        job_timeout=DISCOVERY_JOB_TIMEOUT,
    )
