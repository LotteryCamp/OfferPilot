-- 0019_user_level_fact.sql
-- OfferPilot · 用户级个人事实档案
--
-- 事实归属于用户，同一用户的事实可用于本人全部事项；事项不再拥有事实。
-- 事实实例与版本分开存放：一个实例可有多条版本，同时只有一条 confirmed 版本。
-- 学业表现与其他类别按用户保持单值，其余类别允许同一事实键下多条 active 实例。
--
-- 0011 至 0018 期间按事项保存的事实在此迁入用户级档案：
-- 学业表现按用户合并为一个实例；语言测试、证书与竞赛按原事项拆分实例。
-- 迁移前未归属事项的历史用户级记录一并迁入。

ALTER TABLE core.fact RENAME TO fact_legacy;

CREATE TABLE core.fact (
    fact_id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id    uuid NOT NULL,
    category    varchar(32) NOT NULL,
    fact_key    varchar(64) NOT NULL,
    title       varchar(120),
    status      varchar(16) NOT NULL DEFAULT 'active',
    created_at  timestamptz NOT NULL DEFAULT now(),
    revoked_at  timestamptz,
    CONSTRAINT fk_fact_owner FOREIGN KEY (owner_id)
        REFERENCES core.app_user (id) ON DELETE CASCADE,
    CONSTRAINT ck_fact_category CHECK (
        category IN ('academic', 'language', 'certificate', 'competition', 'experience', 'other')
    ),
    CONSTRAINT ck_fact_status CHECK (status IN ('active', 'revoked')),
    CONSTRAINT ck_fact_revoked CHECK (
        (status = 'active' AND revoked_at IS NULL)
        OR (status = 'revoked' AND revoked_at IS NOT NULL)
    ),
    CONSTRAINT ck_fact_key CHECK (fact_key ~ '^[a-z][a-z0-9_.]{0,63}$')
);

COMMENT ON TABLE core.fact IS
    '用户级个人事实实例；同一用户的事实对本人全部事项可用';
COMMENT ON COLUMN core.fact.category IS
    '事实类别：academic、language、certificate、competition、experience、other';
COMMENT ON COLUMN core.fact.fact_key IS
    '要求自查使用的语义键；与要求侧的 field_key、required_fact_keys 对齐';
COMMENT ON COLUMN core.fact.title IS
    '事实标题；证书、竞赛与个人经历必填，语言测试与其他类别可选';

CREATE TABLE core.fact_version (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    fact_id         uuid NOT NULL,
    version_no      integer NOT NULL,
    value_text      text NOT NULL,
    value_json      jsonb NOT NULL DEFAULT '{}'::jsonb,
    value_hash      char(64) NOT NULL,
    scope           varchar(200),
    valid_from      date,
    trust_level     varchar(16) NOT NULL DEFAULT 'self',
    confirm_status  core.fact_status NOT NULL,
    confirmed_at    timestamptz,
    superseded_at   timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fk_fact_version_fact FOREIGN KEY (fact_id)
        REFERENCES core.fact (fact_id) ON DELETE CASCADE,
    CONSTRAINT uq_fact_version_no UNIQUE (fact_id, version_no),
    CONSTRAINT ck_fact_version_no CHECK (version_no > 0),
    CONSTRAINT ck_fact_value_json CHECK (jsonb_typeof(value_json) = 'object'),
    CONSTRAINT ck_fact_value_hash CHECK (value_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_fact_confirm CHECK (
        (confirm_status IN ('confirmed', 'superseded') AND confirmed_at IS NOT NULL)
        OR (confirm_status IN ('draft', 'revoked') AND confirmed_at IS NULL)
    ),
    CONSTRAINT ck_fact_superseded CHECK (
        (confirm_status = 'superseded') = (superseded_at IS NOT NULL)
    )
);

COMMENT ON TABLE core.fact_version IS
    '事实版本；同一实例同时只有一条 confirmed 版本，历史版本保留为 superseded';
COMMENT ON COLUMN core.fact_version.value_hash IS
    '类别、事实键、标题、范围、生效日、值与展示文本的规范化 SHA-256';

CREATE UNIQUE INDEX uq_fact_version_current
    ON core.fact_version (fact_id)
    WHERE confirm_status = 'confirmed';

CREATE INDEX ix_fact_version_fact
    ON core.fact_version (fact_id, version_no DESC);

CREATE INDEX ix_fact_owner_category
    ON core.fact (owner_id, category, fact_key);

CREATE UNIQUE INDEX uq_fact_single_active
    ON core.fact (owner_id, category, fact_key)
    WHERE status = 'active' AND category IN ('academic', 'other');

ALTER TABLE core.fact ENABLE ROW LEVEL SECURITY;

CREATE POLICY fact_by_owner ON core.fact
    USING (owner_id = (
        SELECT w.owner_id FROM core.workspace w
        WHERE w.id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid))
    WITH CHECK (owner_id = (
        SELECT w.owner_id FROM core.workspace w
        WHERE w.id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid));

ALTER TABLE core.fact_version ENABLE ROW LEVEL SECURITY;

CREATE POLICY fact_version_by_owner ON core.fact_version
    USING (EXISTS (
        SELECT 1 FROM core.fact f WHERE f.fact_id = fact_version.fact_id))
    WITH CHECK (EXISTS (
        SELECT 1 FROM core.fact f WHERE f.fact_id = fact_version.fact_id));

WITH src AS (
    SELECT
        l.*,
        CASE
            WHEN l.fact_type IN ('gpa.rank', 'gpa.score') THEN 'academic'
            WHEN l.fact_type IN ('cet4', 'cet6', 'toefl', 'ielts') THEN 'language'
            WHEN l.fact_type = 'cert' THEN 'certificate'
            WHEN l.fact_type = 'comp' THEN 'competition'
            ELSE NULL
        END AS category
    FROM core.fact_legacy l
    WHERE l.confirm_status IN ('confirmed', 'superseded')
),
keyed AS (
    SELECT
        s.*,
        CASE
            WHEN s.category = 'academic'
            THEN s.owner_id::text || ':' || s.fact_type
            ELSE s.owner_id::text || ':' || COALESCE(s.matter_id::text, '-') || ':' || s.fact_type
        END AS group_key
    FROM src s
    WHERE s.category IS NOT NULL
),
confirmed_rank AS (
    SELECT
        group_key,
        id,
        COALESCE(confirmed_at, created_at) AS chosen_at,
        row_number() OVER (
            PARTITION BY group_key
            ORDER BY COALESCE(confirmed_at, created_at) DESC, created_at DESC, id DESC
        ) AS rn
    FROM keyed
    WHERE confirm_status = 'confirmed'
),
chosen AS (
    SELECT group_key, id AS chosen_id, chosen_at
    FROM confirmed_rank
    WHERE rn = 1
),
instances AS (
    SELECT
        gen_random_uuid() AS fact_id,
        k.group_key,
        k.owner_id,
        k.category,
        k.fact_type,
        min(k.created_at) AS created_at,
        bool_or(k.id = c.chosen_id) AS has_current
    FROM keyed k
    LEFT JOIN chosen c ON c.group_key = k.group_key
    GROUP BY k.group_key, k.owner_id, k.category, k.fact_type
),
inserted AS (
    INSERT INTO core.fact (fact_id, owner_id, category, fact_key, title, status, created_at, revoked_at)
    SELECT
        i.fact_id,
        i.owner_id,
        i.category,
        CASE
            WHEN i.category = 'certificate' THEN 'cert'
            WHEN i.category = 'competition' THEN 'comp'
            ELSE i.fact_type
        END,
        NULL,
        CASE WHEN i.has_current THEN 'active' ELSE 'revoked' END,
        i.created_at,
        CASE WHEN i.has_current THEN NULL ELSE i.created_at END
    FROM instances i
    RETURNING fact_id
),
numbered AS (
    SELECT
        k.*,
        i.fact_id,
        row_number() OVER (
            PARTITION BY k.group_key
            ORDER BY COALESCE(k.confirmed_at, k.created_at), k.created_at, k.id
        ) AS new_version_no
    FROM keyed k
    JOIN instances i ON i.group_key = k.group_key
)
INSERT INTO core.fact_version (
    id, fact_id, version_no, value_text, value_json, value_hash, scope,
    valid_from, trust_level, confirm_status, confirmed_at, superseded_at, created_at
)
SELECT
    n.id,
    n.fact_id,
    n.new_version_no,
    n.value_text,
    n.value_json,
    n.value_hash,
    n.scope,
    n.valid_from,
    n.trust_level,
    CASE
        WHEN n.id = c.chosen_id THEN 'confirmed'::core.fact_status
        ELSE 'superseded'::core.fact_status
    END,
    n.confirmed_at,
    CASE
        WHEN n.id = c.chosen_id THEN NULL
        ELSE COALESCE(n.superseded_at, c.chosen_at, n.created_at)
    END,
    n.created_at
FROM numbered n
LEFT JOIN chosen c ON c.group_key = n.group_key;

-- 迁移表引用的唯一索引与约束随表删除。
DROP TABLE core.fact_legacy;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'offerpilot_app') THEN
        GRANT SELECT, INSERT, UPDATE ON core.fact, core.fact_version TO offerpilot_app;
    END IF;
END $$;