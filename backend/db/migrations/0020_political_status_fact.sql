-- 0020_political_status_fact.sql
-- 政治面貌作为用户级单值事实，取值使用 GB/T 4762-1984 的 01 至 13。

ALTER TABLE core.fact DROP CONSTRAINT ck_fact_category;

ALTER TABLE core.fact ADD CONSTRAINT ck_fact_category CHECK (
    category IN (
        'academic', 'language', 'certificate', 'competition', 'experience',
        'other', 'political'
    )
);

DROP INDEX core.uq_fact_single_active;

CREATE UNIQUE INDEX uq_fact_single_active
    ON core.fact (owner_id, category, fact_key)
    WHERE status = 'active' AND category IN ('academic', 'other', 'political');