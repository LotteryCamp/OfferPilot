-- 0022_basic_info_fact.sql
-- 基本信息作为用户级单值事实；政治面貌并入 basic 类别。

ALTER TABLE core.fact DROP CONSTRAINT ck_fact_category;

ALTER TABLE core.fact ADD CONSTRAINT ck_fact_category CHECK (
    category IN (
        'basic', 'academic', 'language', 'certificate', 'competition',
        'experience', 'other'
    )
);

UPDATE core.fact
SET category = 'basic'
WHERE category = 'political';

DROP INDEX core.uq_fact_single_active;

CREATE UNIQUE INDEX uq_fact_single_active
    ON core.fact (owner_id, category, fact_key)
    WHERE status = 'active' AND category IN ('academic', 'basic', 'other');

COMMENT ON COLUMN core.fact.category IS
    '事实类别：basic、academic、language、certificate、competition、experience、other';

-- 类别参与 value_hash 的规范化载荷；迁移后按 basic 重算政治面貌的版本指纹。
UPDATE core.fact_version AS v
SET value_hash = encode(
    sha256(convert_to(
        '{"category":"basic","fact_key":"political_status","title":'
        || CASE
               WHEN f.title IS NULL THEN 'null'
               ELSE to_json(f.title)::text
           END
        || ',"value_json":' || replace(v.value_json::text, ' ', '')
        || ',"value_text":' || to_json(v.value_text)::text
        || '}',
        'UTF8'
    )),
    'hex'
)
FROM core.fact AS f
WHERE f.fact_id = v.fact_id
  AND f.category = 'basic'
  AND f.fact_key = 'political_status';