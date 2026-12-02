-- 0024_remove_custom_language_fact.sql
-- 语言测试只保留固定键；旧的自定义语言测试实例停用并保留历史版本。

UPDATE core.fact
SET status = 'revoked',
    revoked_at = now()
WHERE status = 'active'
  AND category = 'language'
  AND fact_key NOT IN ('cet4', 'cet6', 'toefl', 'ielts');

ALTER TABLE core.fact
    ADD CONSTRAINT ck_fact_language_key CHECK (
        category <> 'language'
        OR status = 'revoked'
        OR fact_key IN ('cet4', 'cet6', 'toefl', 'ielts')
    );

COMMENT ON COLUMN core.fact.category IS
    '事实类别：basic、academic、language、certificate、competition、experience、other；language 仅保留固定键';