-- 0023_model_fact_access_consent.sql
-- OfferPilot · 模型访问个人事实授权
--
-- 常驻授权归属用户并覆盖全部事项与全部模型处理用途；同一用户同时只有一条 active 记录。
-- 临时同意只在常驻授权关闭时创建，绑定一次运行或一次材料草拟，使用后失效。
-- 关闭常驻授权同时撤销未使用的临时同意。

DROP TABLE core.model_transfer_consent;

CREATE TABLE core.model_fact_access_consent (
    id              uuid PRIMARY KEY,
    workspace_id    uuid NOT NULL REFERENCES core.workspace (id) ON DELETE CASCADE,
    owner_id        uuid NOT NULL REFERENCES core.app_user (id) ON DELETE CASCADE,
    fact_categories text[] NOT NULL,
    scope_version   text NOT NULL,
    disclosure      jsonb NOT NULL,
    consent_status  text NOT NULL,
    version_no      integer NOT NULL,
    created_at      timestamptz NOT NULL,
    revoked_at      timestamptz,
    CONSTRAINT ck_model_fact_access_consent_status
        CHECK (consent_status IN ('active', 'revoked')),
    CONSTRAINT ck_model_fact_access_consent_revoked
        CHECK (
            (consent_status = 'active' AND revoked_at IS NULL)
            OR (consent_status = 'revoked' AND revoked_at IS NOT NULL)
        ),
    CONSTRAINT ck_model_fact_access_consent_version
        CHECK (version_no > 0),
    CONSTRAINT ck_model_fact_access_consent_categories
        CHECK (cardinality(fact_categories) > 0),
    CONSTRAINT ck_model_fact_access_consent_scope_version
        CHECK (scope_version <> ''),
    CONSTRAINT ck_model_fact_access_consent_disclosure
        CHECK (jsonb_typeof(disclosure) = 'object'),
    CONSTRAINT uq_model_fact_access_consent_version
        UNIQUE (owner_id, version_no)
);

CREATE UNIQUE INDEX uq_model_fact_access_consent_active
    ON core.model_fact_access_consent (owner_id)
    WHERE consent_status = 'active';

CREATE INDEX ix_model_fact_access_consent_owner
    ON core.model_fact_access_consent (owner_id, created_at DESC);

ALTER TABLE core.model_fact_access_consent ENABLE ROW LEVEL SECURITY;

CREATE POLICY model_fact_access_consent_by_owner
    ON core.model_fact_access_consent
    USING (
        workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
        AND EXISTS (
            SELECT 1
            FROM core.workspace w
            WHERE w.id = model_fact_access_consent.workspace_id
              AND w.owner_id = model_fact_access_consent.owner_id
        )
    )
    WITH CHECK (
        workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
        AND EXISTS (
            SELECT 1
            FROM core.workspace w
            WHERE w.id = model_fact_access_consent.workspace_id
              AND w.owner_id = model_fact_access_consent.owner_id
        )
    );

CREATE TABLE core.model_fact_access_grant (
    id                  uuid PRIMARY KEY,
    workspace_id        uuid NOT NULL REFERENCES core.workspace (id) ON DELETE CASCADE,
    owner_id            uuid NOT NULL REFERENCES core.app_user (id) ON DELETE CASCADE,
    operation_type      text NOT NULL,
    operation_ref       uuid NOT NULL,
    fact_categories     text[] NOT NULL,
    fact_scope          jsonb NOT NULL,
    scope_version       text NOT NULL,
    disclosure          jsonb NOT NULL,
    status              text NOT NULL,
    expires_at          timestamptz NOT NULL,
    bound_operation_id  text,
    created_at          timestamptz NOT NULL,
    used_at             timestamptz,
    CONSTRAINT ck_model_fact_access_grant_operation_type
        CHECK (operation_type IN ('agent_run', 'material_draft')),
    CONSTRAINT ck_model_fact_access_grant_status
        CHECK (status IN ('active', 'used', 'expired', 'revoked')),
    CONSTRAINT ck_model_fact_access_grant_lifecycle
        CHECK (
            (status = 'active' AND bound_operation_id IS NULL AND used_at IS NULL)
            OR (status = 'used' AND bound_operation_id IS NOT NULL AND used_at IS NOT NULL)
            OR (
                status IN ('expired', 'revoked')
                AND bound_operation_id IS NULL
                AND used_at IS NULL
            )
        ),
    CONSTRAINT ck_model_fact_access_grant_categories
        CHECK (cardinality(fact_categories) > 0),
    CONSTRAINT ck_model_fact_access_grant_scope_version
        CHECK (scope_version <> ''),
    CONSTRAINT ck_model_fact_access_grant_fact_scope
        CHECK (jsonb_typeof(fact_scope) = 'object'),
    CONSTRAINT ck_model_fact_access_grant_disclosure
        CHECK (jsonb_typeof(disclosure) = 'object')
);

CREATE INDEX ix_model_fact_access_grant_owner
    ON core.model_fact_access_grant (owner_id, status, expires_at DESC);

CREATE INDEX ix_model_fact_access_grant_operation
    ON core.model_fact_access_grant (operation_ref, operation_type, created_at DESC);

CREATE UNIQUE INDEX uq_model_fact_access_grant_bound_operation
    ON core.model_fact_access_grant (owner_id, bound_operation_id)
    WHERE bound_operation_id IS NOT NULL;

ALTER TABLE core.model_fact_access_grant ENABLE ROW LEVEL SECURITY;

CREATE POLICY model_fact_access_grant_by_owner
    ON core.model_fact_access_grant
    USING (
        workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
        AND EXISTS (
            SELECT 1
            FROM core.workspace w
            WHERE w.id = model_fact_access_grant.workspace_id
              AND w.owner_id = model_fact_access_grant.owner_id
        )
    )
    WITH CHECK (
        workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
        AND EXISTS (
            SELECT 1
            FROM core.workspace w
            WHERE w.id = model_fact_access_grant.workspace_id
              AND w.owner_id = model_fact_access_grant.owner_id
        )
    );

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'offerpilot_app') THEN
        GRANT SELECT, INSERT, UPDATE ON core.model_fact_access_consent TO offerpilot_app;
        GRANT SELECT, INSERT, UPDATE ON core.model_fact_access_grant TO offerpilot_app;
    END IF;
END $$;

COMMENT ON TABLE core.model_fact_access_consent IS
    '用户允许外部模型读取本人个人事实的常驻授权；覆盖全部事项与全部模型处理用途';
COMMENT ON COLUMN core.model_fact_access_consent.fact_categories IS
    '授权覆盖的个人事实类别';
COMMENT ON COLUMN core.model_fact_access_consent.scope_version IS
    '授权披露版本；版本变化时既有授权不再生效';
COMMENT ON COLUMN core.model_fact_access_consent.disclosure IS
    '授予时展示的披露快照';

COMMENT ON TABLE core.model_fact_access_grant IS
    '常驻授权关闭时的单次事实访问同意；绑定一次运行或一次材料草拟，使用后失效';
COMMENT ON COLUMN core.model_fact_access_grant.operation_ref IS
    '临时同意对应的事项标识';
COMMENT ON COLUMN core.model_fact_access_grant.fact_scope IS
    '临时同意的事实范围：事项相关值或指定事实标识';
COMMENT ON COLUMN core.model_fact_access_grant.bound_operation_id IS
    '使用该临时同意的运行标识';