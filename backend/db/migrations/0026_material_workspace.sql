-- 0026_material_workspace.sql
-- OfferPilot · 事项材料、版本与 DOCX 导出件
--
-- 材料归属于事项，按事项所属工作区启用行级安全策略。
-- 版本号在材料内递增；草稿版本可编辑，定稿版本冻结。
-- 导出件按工作区与所有者隔离，只保存私有存储键与摘要。

CREATE TABLE core.material (
    id                 uuid PRIMARY KEY,
    matter_id          uuid NOT NULL REFERENCES core.matter (id) ON DELETE CASCADE,
    requirement_id     uuid REFERENCES core.requirement (id) ON DELETE SET NULL,
    material_type      text NOT NULL,
    current_version_id uuid,
    created_at         timestamptz NOT NULL,
    CONSTRAINT ck_material_type_length
        CHECK (char_length(material_type) BETWEEN 1 AND 48),
    CONSTRAINT ck_material_type_single_line
        CHECK (material_type !~ '[\r\n]'),
    CONSTRAINT uq_material_matter_type_requirement
        UNIQUE NULLS NOT DISTINCT (matter_id, material_type, requirement_id)
);

CREATE INDEX ix_material_matter
    ON core.material (matter_id, created_at);

CREATE TABLE core.material_version (
    id                     uuid PRIMARY KEY,
    material_id            uuid NOT NULL REFERENCES core.material (id) ON DELETE CASCADE,
    version_no             integer NOT NULL,
    content                jsonb NOT NULL,
    diff                   jsonb NOT NULL,
    accepted_patches       jsonb NOT NULL,
    missing_fact_keys      text[] NOT NULL DEFAULT '{}',
    basis                  jsonb NOT NULL,
    authors                text,
    contributors           text,
    contribution_confirmed boolean NOT NULL DEFAULT false,
    status                 text NOT NULL,
    operation_id           uuid NOT NULL,
    finalize_operation_id  uuid,
    created_at             timestamptz NOT NULL,
    finalized_at           timestamptz,
    CONSTRAINT ck_material_version_no
        CHECK (version_no > 0),
    CONSTRAINT ck_material_version_status
        CHECK (status IN ('draft', 'final', 'frozen')),
    CONSTRAINT ck_material_version_contribution
        CHECK (status <> 'final' OR contribution_confirmed),
    CONSTRAINT ck_material_version_content
        CHECK (jsonb_typeof(content) = 'object'),
    CONSTRAINT ck_material_version_diff
        CHECK (jsonb_typeof(diff) = 'object'),
    CONSTRAINT ck_material_version_patches
        CHECK (jsonb_typeof(accepted_patches) = 'object'),
    CONSTRAINT ck_material_version_basis
        CHECK (jsonb_typeof(basis) = 'object'),
    CONSTRAINT uq_material_version_no
        UNIQUE (material_id, version_no),
    CONSTRAINT uq_material_version_operation
        UNIQUE (material_id, operation_id),
    CONSTRAINT uq_material_version_finalize_operation
        UNIQUE (material_id, finalize_operation_id)
);

CREATE INDEX ix_material_version_material
    ON core.material_version (material_id, version_no DESC);

ALTER TABLE core.material
    ADD CONSTRAINT fk_material_current_version
    FOREIGN KEY (current_version_id)
    REFERENCES core.material_version (id)
    ON DELETE SET NULL
    DEFERRABLE INITIALLY DEFERRED;

CREATE TABLE core.material_export (
    id            uuid PRIMARY KEY,
    version_id    uuid NOT NULL REFERENCES core.material_version (id) ON DELETE CASCADE,
    workspace_id  uuid NOT NULL REFERENCES core.workspace (id) ON DELETE CASCADE,
    owner_id      uuid NOT NULL REFERENCES core.app_user (id) ON DELETE CASCADE,
    object_key    text NOT NULL,
    content_hash  char(64) NOT NULL,
    byte_size     integer NOT NULL,
    filename      text NOT NULL,
    is_draft      boolean NOT NULL,
    operation_id  uuid NOT NULL,
    created_at    timestamptz NOT NULL,
    CONSTRAINT ck_material_export_hash
        CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_material_export_size
        CHECK (byte_size >= 0),
    CONSTRAINT ck_material_export_filename
        CHECK (filename <> ''),
    CONSTRAINT uq_material_export_operation
        UNIQUE (version_id, operation_id)
);

CREATE INDEX ix_material_export_version
    ON core.material_export (version_id, created_at DESC);

CREATE INDEX ix_material_export_owner
    ON core.material_export (owner_id, created_at DESC);

CREATE TABLE core.material_operation (
    operation_id  uuid NOT NULL,
    workspace_id  uuid NOT NULL REFERENCES core.workspace (id) ON DELETE CASCADE,
    owner_id      uuid NOT NULL REFERENCES core.app_user (id) ON DELETE CASCADE,
    material_id   uuid NOT NULL REFERENCES core.material (id) ON DELETE CASCADE,
    status        text NOT NULL,
    created_at    timestamptz NOT NULL,
    updated_at    timestamptz NOT NULL,
    PRIMARY KEY (owner_id, operation_id),
    CONSTRAINT ck_material_operation_status
        CHECK (status IN ('running', 'cancel_requested', 'completed', 'failed'))
);

CREATE INDEX ix_material_operation_material
    ON core.material_operation (material_id, created_at DESC);

ALTER TABLE core.material ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.material_version ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.material_export ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.material_operation ENABLE ROW LEVEL SECURITY;

CREATE POLICY material_by_matter
    ON core.material
    USING (EXISTS (
        SELECT 1 FROM core.matter m
        WHERE m.id = material.matter_id
          AND m.workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
    ))
    WITH CHECK (EXISTS (
        SELECT 1 FROM core.matter m
        WHERE m.id = material.matter_id
          AND m.workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
    ));

CREATE POLICY material_version_by_material
    ON core.material_version
    USING (EXISTS (
        SELECT 1
        FROM core.material mat
        JOIN core.matter m ON m.id = mat.matter_id
        WHERE mat.id = material_version.material_id
          AND m.workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
    ))
    WITH CHECK (EXISTS (
        SELECT 1
        FROM core.material mat
        JOIN core.matter m ON m.id = mat.matter_id
        WHERE mat.id = material_version.material_id
          AND m.workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
    ));

CREATE POLICY material_export_by_owner
    ON core.material_export
    USING (
        workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
        AND EXISTS (
            SELECT 1
            FROM core.workspace w
            WHERE w.id = material_export.workspace_id
              AND w.owner_id = material_export.owner_id
        )
    )
    WITH CHECK (
        workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
        AND EXISTS (
            SELECT 1
            FROM core.workspace w
            WHERE w.id = material_export.workspace_id
              AND w.owner_id = material_export.owner_id
        )
    );

CREATE POLICY material_operation_by_owner
    ON core.material_operation
    USING (
        workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
        AND EXISTS (
            SELECT 1
            FROM core.workspace w
            WHERE w.id = material_operation.workspace_id
              AND w.owner_id = material_operation.owner_id
        )
    )
    WITH CHECK (
        workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
        AND EXISTS (
            SELECT 1
            FROM core.workspace w
            WHERE w.id = material_operation.workspace_id
              AND w.owner_id = material_operation.owner_id
        )
    );

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'offerpilot_app') THEN
        GRANT SELECT, INSERT, UPDATE ON core.material TO offerpilot_app;
        GRANT SELECT, INSERT, UPDATE ON core.material_version TO offerpilot_app;
        GRANT SELECT, INSERT ON core.material_export TO offerpilot_app;
        GRANT SELECT, INSERT, UPDATE ON core.material_operation TO offerpilot_app;
    END IF;
END $$;

COMMENT ON TABLE core.material IS
    '事项内私有材料；同一事项、材料类型与关联要求只允许一条';
COMMENT ON COLUMN core.material.current_version_id IS
    '材料当前指向的最新版本';
COMMENT ON TABLE core.material_version IS
    '材料版本；版本号只增，草稿可编辑，定稿后冻结';
COMMENT ON COLUMN core.material_version.content IS
    '生效区块：{"blocks":[{"block_id","title","text"}]}';
COMMENT ON COLUMN core.material_version.diff IS
    '区块建议：base_text、candidate_text、reason 与 fact_refs';
COMMENT ON COLUMN core.material_version.accepted_patches IS
    '区块决定与决定时间';
COMMENT ON COLUMN core.material_version.basis IS
    '版本依据：base_version_id、fact_access_mode 与事实版本引用';
COMMENT ON COLUMN core.material_version.operation_id IS
    '创建该版本所用幂等键';
COMMENT ON COLUMN core.material_version.finalize_operation_id IS
    '定稿该版本所用幂等键';
COMMENT ON TABLE core.material_export IS
    '材料 DOCX 导出件；只保存私有存储键、摘要与元数据';
COMMENT ON TABLE core.material_operation IS
    '材料草拟操作状态；记录取消请求并与最终写入串行';
