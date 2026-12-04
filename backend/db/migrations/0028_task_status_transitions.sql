-- 0028_task_status_transitions.sql
-- OfferPilot · 任务状态推进与状态事件
--
-- 任务确认后按依赖直接落为 ready 或 blocked，状态列不设默认值。
-- 每次状态变化在 core.task_status_event 写入一条事件，取消与完成同样留痕。

ALTER TABLE core.task ALTER COLUMN status DROP DEFAULT;

UPDATE core.task AS t
SET status = CASE
    WHEN COALESCE(cardinality(t.depends_on), 0) = 0 THEN 'ready'::core.task_status
    WHEN EXISTS (
        SELECT 1
        FROM unnest(t.depends_on) AS dependency_id(value)
        LEFT JOIN core.task AS dependency ON dependency.id = dependency_id.value
        WHERE dependency.id IS NULL OR dependency.status <> 'done'
    ) THEN 'blocked'::core.task_status
    ELSE 'ready'::core.task_status
END
WHERE t.status = 'pending';

CREATE TABLE core.task_status_event (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    task_id             uuid NOT NULL,
    matter_id           uuid NOT NULL,
    from_status         core.task_status,
    to_status           core.task_status NOT NULL,
    completion_evidence text,
    actor_id            uuid NOT NULL,
    created_at          timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fk_task_status_event_task FOREIGN KEY (task_id)
        REFERENCES core.task (id) ON DELETE CASCADE,
    CONSTRAINT fk_task_status_event_matter FOREIGN KEY (matter_id)
        REFERENCES core.matter (id) ON DELETE CASCADE,
    CONSTRAINT fk_task_status_event_actor FOREIGN KEY (actor_id)
        REFERENCES core.app_user (id) ON DELETE RESTRICT,
    CONSTRAINT ck_task_status_event_change CHECK (
        from_status IS NULL OR from_status <> to_status
    ),
    CONSTRAINT ck_task_status_event_evidence CHECK (
        (to_status = 'done'
            AND completion_evidence IS NOT NULL
            AND length(btrim(completion_evidence)) > 0)
        OR (to_status <> 'done' AND completion_evidence IS NULL)
    )
);

CREATE INDEX ix_task_status_event_task ON core.task_status_event (task_id, created_at, id);
CREATE INDEX ix_task_status_event_matter ON core.task_status_event (matter_id, created_at DESC);

COMMENT ON TABLE core.task_status_event IS
    '任务状态事件：每次状态变化的前后状态、操作者、完成证据与时间；只追加不修改';
COMMENT ON COLUMN core.task_status_event.from_status IS
    '变化前状态；任务首次写入时为 NULL';
COMMENT ON COLUMN core.task_status_event.completion_evidence IS
    '完成任务时保存的完成证据；其他状态为空';

ALTER TABLE core.task_status_event ENABLE ROW LEVEL SECURITY;

CREATE POLICY task_status_event_by_matter ON core.task_status_event
    USING (EXISTS (
        SELECT 1 FROM core.matter m
        WHERE m.id = task_status_event.matter_id
          AND m.workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
    ))
    WITH CHECK (EXISTS (
        SELECT 1 FROM core.matter m
        WHERE m.id = task_status_event.matter_id
          AND m.workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
    ));

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'offerpilot_app') THEN
        GRANT SELECT, INSERT ON core.task_status_event TO offerpilot_app;
    END IF;
END
$$;

INSERT INTO core.task_status_event
    (task_id, matter_id, from_status, to_status, completion_evidence, actor_id, created_at)
SELECT id, matter_id, NULL, status, completion_evidence, executor_id, created_at
FROM core.task;