-- 0029_source_discovery.sql
-- OfferPilot · 公开来源自动发现
--
-- 关键词发现、搜索服务与官方站点爬虫的候选留痕、来源刷新记录与站点清单。
-- 来源与快照仍由既有登记规则写入；发现运行与候选按事项工作区隔离。

ALTER TABLE ops.source
    ADD COLUMN origin varchar(24) NOT NULL DEFAULT 'manual_url';

ALTER TABLE ops.source
    ADD CONSTRAINT ck_source_origin CHECK (
        origin IN ('manual_url', 'search_api', 'site_crawler', 'patrol')
    );

COMMENT ON COLUMN ops.source.origin IS
    '来源首次登记方式：manual_url、search_api、site_crawler、patrol';

ALTER TABLE core.matter
    ADD COLUMN patrol_enabled boolean NOT NULL DEFAULT false;

COMMENT ON COLUMN core.matter.patrol_enabled IS
    '事项是否参与定时关键词发现；来源刷新不受该开关影响';

CREATE OR REPLACE VIEW core.v_matter_overview
WITH (security_invoker = true) AS
SELECT
    m.id,
    m.workspace_id,
    m.type_code,
    mt.name AS type_name,
    m.goal,
    m.status,
    m.scope_year,
    m.scope_attrs,
    m.archived_at,
    m.created_at,
    m.updated_at,
    COALESCE(t.task_total, 0) AS task_total,
    COALESCE(t.task_done, 0) AS task_done,
    COALESCE(t.task_total, 0) - COALESCE(t.task_done, 0) AS task_open,
    lp.id AS latest_plan_id,
    lp.status AS latest_plan_status,
    lp.version_no AS latest_plan_version,
    m.patrol_enabled
FROM core.matter m
JOIN core.matter_type mt ON mt.type_code = m.type_code
LEFT JOIN LATERAL (
    SELECT
        count(*)::integer AS task_total,
        count(*) FILTER (WHERE status = 'done')::integer AS task_done
    FROM core.task
    WHERE matter_id = m.id
) t ON true
LEFT JOIN LATERAL (
    SELECT id, status, version_no
    FROM core.candidate_plan
    WHERE matter_id = m.id
    ORDER BY version_no DESC
    LIMIT 1
) lp ON true;

COMMENT ON VIEW core.v_matter_overview IS
    '事项列表：类型、任务完成数、最新候选计划、巡检开关';

CREATE TABLE core.retrieval_run (
    id          uuid PRIMARY KEY,
    workspace_id uuid NOT NULL REFERENCES core.workspace (id) ON DELETE CASCADE,
    user_id     uuid NOT NULL REFERENCES core.app_user (id) ON DELETE RESTRICT,
    matter_id   uuid NOT NULL REFERENCES core.matter (id) ON DELETE CASCADE,
    trigger     varchar(24) NOT NULL,
    status      varchar(24) NOT NULL,
    queries     jsonb NOT NULL DEFAULT '[]'::jsonb,
    provider    varchar(24) NOT NULL DEFAULT 'mixed',
    stats       jsonb NOT NULL DEFAULT '{}'::jsonb,
    error       jsonb,
    operation_id varchar(200),
    created_at  timestamptz NOT NULL DEFAULT now(),
    started_at  timestamptz,
    finished_at timestamptz,
    CONSTRAINT ck_retrieval_run_trigger CHECK (
        trigger IN ('user', 'matter_created', 'agent_run', 'patrol')
    ),
    CONSTRAINT ck_retrieval_run_status CHECK (
        status IN ('queued', 'running', 'succeeded', 'partial', 'failed', 'interrupted')
    ),
    CONSTRAINT ck_retrieval_run_provider CHECK (
        provider IN ('bocha', 'serper', 'crawler', 'mixed')
    ),
    CONSTRAINT ck_retrieval_run_queries CHECK (jsonb_typeof(queries) = 'array'),
    CONSTRAINT ck_retrieval_run_stats CHECK (jsonb_typeof(stats) = 'object'),
    CONSTRAINT ck_retrieval_run_error CHECK (
        error IS NULL OR jsonb_typeof(error) = 'object'
    )
);

COMMENT ON TABLE core.retrieval_run IS
    '关键词发现运行；查询、通道、状态与统计属于当前用户和当前事项';

CREATE UNIQUE INDEX uq_retrieval_run_operation
    ON core.retrieval_run (matter_id, operation_id)
    WHERE operation_id IS NOT NULL;
CREATE INDEX ix_retrieval_run_matter
    ON core.retrieval_run (matter_id, created_at DESC);
CREATE INDEX ix_retrieval_run_active
    ON core.retrieval_run (matter_id, status)
    WHERE status IN ('queued', 'running');

ALTER TABLE core.retrieval_run ENABLE ROW LEVEL SECURITY;

CREATE POLICY retrieval_run_by_matter ON core.retrieval_run
    USING (EXISTS (
        SELECT 1 FROM core.matter m
        WHERE m.id = retrieval_run.matter_id
          AND m.workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
    ))
    WITH CHECK (EXISTS (
        SELECT 1 FROM core.matter m
        WHERE m.id = retrieval_run.matter_id
          AND m.workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
    ));

CREATE TABLE core.retrieval_item (
    id          uuid PRIMARY KEY,
    run_id      uuid NOT NULL REFERENCES core.retrieval_run (id) ON DELETE CASCADE,
    provider    varchar(24) NOT NULL,
    rank        integer NOT NULL,
    url         varchar(500) NOT NULL,
    canonical_url varchar(500) NOT NULL,
    title       varchar(500),
    snippet     text,
    score       integer,
    decision    varchar(24) NOT NULL,
    reason      varchar(64),
    source_id   uuid REFERENCES ops.source (id) ON DELETE SET NULL,
    snapshot_id uuid REFERENCES ops.snapshot (id) ON DELETE SET NULL,
    read_error_code varchar(64),
    created_at  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_retrieval_item_provider CHECK (
        provider IN ('bocha', 'serper', 'crawler')
    ),
    CONSTRAINT ck_retrieval_item_decision CHECK (
        decision IN ('registered', 'rejected', 'read_failed', 'duplicate', 'skipped')
    )
);

COMMENT ON TABLE core.retrieval_item IS
    '发现候选及其处置；拒绝与读取失败保留原因，便于来源页复核';

CREATE UNIQUE INDEX uq_retrieval_item_url
    ON core.retrieval_item (run_id, canonical_url);
CREATE INDEX ix_retrieval_item_run
    ON core.retrieval_item (run_id, decision);

ALTER TABLE core.retrieval_item ENABLE ROW LEVEL SECURITY;

CREATE POLICY retrieval_item_by_run ON core.retrieval_item
    USING (EXISTS (
        SELECT 1
        FROM core.retrieval_run r
        JOIN core.matter m ON m.id = r.matter_id
        WHERE r.id = retrieval_item.run_id
          AND m.workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
    ))
    WITH CHECK (EXISTS (
        SELECT 1
        FROM core.retrieval_run r
        JOIN core.matter m ON m.id = r.matter_id
        WHERE r.id = retrieval_item.run_id
          AND m.workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
    ));

CREATE TABLE ops.source_refresh_run (
    id          uuid PRIMARY KEY,
    status      varchar(24) NOT NULL,
    stats       jsonb NOT NULL DEFAULT '{}'::jsonb,
    started_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    CONSTRAINT ck_source_refresh_run_status CHECK (
        status IN ('running', 'succeeded', 'partial', 'failed', 'interrupted')
    ),
    CONSTRAINT ck_source_refresh_run_stats CHECK (jsonb_typeof(stats) = 'object')
);

COMMENT ON TABLE ops.source_refresh_run IS
    '定时刷新已登记来源的系统运行记录；不含用户查询与个人字段';

CREATE TABLE ops.source_refresh_item (
    id          uuid PRIMARY KEY,
    run_id      uuid NOT NULL REFERENCES ops.source_refresh_run (id) ON DELETE CASCADE,
    source_id   uuid NOT NULL REFERENCES ops.source (id) ON DELETE RESTRICT,
    previous_snapshot_id uuid REFERENCES ops.snapshot (id) ON DELETE SET NULL,
    new_snapshot_id uuid REFERENCES ops.snapshot (id) ON DELETE SET NULL,
    outcome     varchar(24) NOT NULL,
    error_code  varchar(64),
    created_at  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_source_refresh_item_outcome CHECK (
        outcome IN ('unchanged', 'updated', 'failed')
    )
);

COMMENT ON TABLE ops.source_refresh_item IS
    '单个来源的刷新结果；失败不改变来源状态与当前快照';

CREATE INDEX ix_source_refresh_item_run
    ON ops.source_refresh_item (run_id, outcome);
CREATE INDEX ix_source_refresh_item_source
    ON ops.source_refresh_item (source_id, created_at DESC);

CREATE TABLE ops.official_site (
    id          uuid PRIMARY KEY,
    school      varchar(120) NOT NULL,
    domain      varchar(255) NOT NULL,
    enabled     boolean NOT NULL DEFAULT true,
    notes       text,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_official_site_domain UNIQUE (domain)
);

COMMENT ON TABLE ops.official_site IS
    '官方站点清单；管理员维护学校名称、域名与通知入口';

CREATE TRIGGER trg_official_site_touch
    BEFORE UPDATE ON ops.official_site
    FOR EACH ROW EXECUTE FUNCTION core.touch_updated_at();

CREATE TABLE ops.official_site_entry (
    id          uuid PRIMARY KEY,
    site_id     uuid NOT NULL REFERENCES ops.official_site (id) ON DELETE CASCADE,
    url         varchar(500) NOT NULL,
    label       varchar(120),
    enabled     boolean NOT NULL DEFAULT true,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_official_site_entry_url UNIQUE (site_id, url)
);

COMMENT ON TABLE ops.official_site_entry IS
    '官方站点的通知列表入口；爬虫按入口解析同域链接与分页';

CREATE INDEX ix_official_site_entry_site
    ON ops.official_site_entry (site_id) WHERE enabled;

CREATE TRIGGER trg_official_site_entry_touch
    BEFORE UPDATE ON ops.official_site_entry
    FOR EACH ROW EXECUTE FUNCTION core.touch_updated_at();

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'offerpilot_app') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON core.retrieval_run TO offerpilot_app;
        GRANT SELECT, INSERT, UPDATE, DELETE ON core.retrieval_item TO offerpilot_app;
        GRANT SELECT, INSERT, UPDATE ON ops.source_refresh_run TO offerpilot_app;
        GRANT SELECT, INSERT ON ops.source_refresh_item TO offerpilot_app;
        GRANT SELECT, INSERT, UPDATE, DELETE
            ON ops.official_site, ops.official_site_entry TO offerpilot_app;
    END IF;
END $$;