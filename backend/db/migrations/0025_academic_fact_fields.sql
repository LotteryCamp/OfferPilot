-- Preserve separate course counts as history and create a combined fact from complete pairs.
WITH totals AS (
    SELECT f.owner_id,
           sum((v.value_json ->> 'count')::numeric) AS count,
           max(v.confirmed_at) AS confirmed_at
    FROM core.fact f
    JOIN core.fact_version v ON v.fact_id = f.fact_id
    WHERE f.category = 'academic'
      AND f.fact_key IN ('makeup_courses', 'repeat_courses')
      AND f.status = 'active'
      AND v.confirm_status = 'confirmed'
      AND jsonb_typeof(v.value_json -> 'count') = 'number'
      AND v.value_json ->> 'count' ~ '^[0-9]+$'
    GROUP BY f.owner_id
    HAVING count(DISTINCT f.fact_key) = 2
), instances AS (
    INSERT INTO core.fact (owner_id, category, fact_key)
    SELECT owner_id, 'academic', 'makeup_or_repeat_courses'
    FROM totals
    RETURNING fact_id, owner_id
)
INSERT INTO core.fact_version (
    fact_id, version_no, value_text, value_json, value_hash, confirm_status, confirmed_at
)
SELECT i.fact_id, 1, format('补考／重修 %s 门', t.count), jsonb_build_object('count', t.count),
       encode(sha256(convert_to(format(
           '{"category":"academic","fact_key":"makeup_or_repeat_courses","title":null,"value_json":{"count":%s},"value_text":"补考／重修 %s 门"}',
           t.count, t.count
       ), 'UTF8')), 'hex'),
       'confirmed', t.confirmed_at
FROM instances i
JOIN totals t USING (owner_id);

UPDATE core.fact
SET status = 'revoked', revoked_at = now()
WHERE status = 'active'
  AND ((category = 'academic' AND fact_key IN ('makeup_courses', 'repeat_courses'))
       OR (category = 'other' AND fact_key = 'non_graduation_year_credits_completed'));

ALTER TABLE core.fact ADD CONSTRAINT ck_fact_legacy_course_count_inactive
    CHECK (category <> 'academic' OR fact_key NOT IN ('makeup_courses', 'repeat_courses')
           OR status = 'revoked');
