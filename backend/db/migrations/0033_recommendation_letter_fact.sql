-- 0033_recommendation_letter_fact.sql
-- OfferPilot · 推荐信事实与电子文档
--
-- 推荐信作为用户级多实例事实，事实键为 letters。
-- 电子文档按所有者保存在私有文件存储，数据库保存对象键与摘要。
-- 事实版本引用同一用户的文档；被引用的文档不能被删除。

CREATE TABLE core.fact_document (
    document_id   uuid PRIMARY KEY,
    owner_id      uuid NOT NULL REFERENCES core.app_user (id) ON DELETE CASCADE,
    object_key    text NOT NULL,
    filename      text NOT NULL,
    content_type  varchar(100) NOT NULL,
    byte_size     integer NOT NULL,
    content_hash  char(64) NOT NULL,
    created_at    timestamptz NOT NULL,
    CONSTRAINT ck_fact_document_object_key CHECK (object_key <> ''),
    CONSTRAINT ck_fact_document_filename
        CHECK (char_length(filename) BETWEEN 1 AND 200),
    CONSTRAINT ck_fact_document_content_type CHECK (content_type <> ''),
    CONSTRAINT ck_fact_document_size CHECK (byte_size > 0),
    CONSTRAINT ck_fact_document_hash
        CHECK (content_hash ~ '^[0-9a-f]{64}$')
);

CREATE INDEX ix_fact_document_owner
    ON core.fact_document (owner_id, created_at DESC);

ALTER TABLE core.fact_document ENABLE ROW LEVEL SECURITY;

CREATE POLICY fact_document_by_owner ON core.fact_document
    USING (owner_id = (
        SELECT w.owner_id FROM core.workspace w
        WHERE w.id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid))
    WITH CHECK (owner_id = (
        SELECT w.owner_id FROM core.workspace w
        WHERE w.id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid));

ALTER TABLE core.fact_version
    ADD COLUMN document_id uuid
    REFERENCES core.fact_document (document_id) ON DELETE RESTRICT;

CREATE INDEX ix_fact_version_document
    ON core.fact_version (document_id)
    WHERE document_id IS NOT NULL;

ALTER TABLE core.fact DROP CONSTRAINT ck_fact_category;

ALTER TABLE core.fact ADD CONSTRAINT ck_fact_category CHECK (
    category IN (
        'basic', 'academic', 'language', 'certificate', 'competition',
        'experience', 'recommendation', 'other'
    )
);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'offerpilot_app') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON core.fact_document TO offerpilot_app;
    END IF;
END $$;

COMMENT ON TABLE core.fact_document IS
    '用户级私有电子文档；保存对象键、摘要与展示元数据';
COMMENT ON COLUMN core.fact_document.object_key IS
    '私有文件存储中的对象键，由服务端按所有者与文档标识生成';
COMMENT ON COLUMN core.fact_version.document_id IS
    '推荐信版本引用的电子文档；其他类别为空';
COMMENT ON COLUMN core.fact.category IS
    '事实类别：basic、academic、language、certificate、competition、experience、recommendation、other';