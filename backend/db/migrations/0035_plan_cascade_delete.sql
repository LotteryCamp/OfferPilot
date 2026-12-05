CREATE OR REPLACE FUNCTION core.check_plan_item() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    plan_status   core.plan_status;
    plan_matter   uuid;
    req_matter    uuid;
    invalid_id    uuid;
    deleting_plan text := current_setting('app.deleting_plan', true);
BEGIN
    IF TG_OP = 'DELETE' THEN
        SELECT status INTO plan_status
          FROM core.candidate_plan
         WHERE id = OLD.plan_id;

        IF NOT FOUND THEN
            RETURN OLD;
        END IF;

        IF plan_status <> 'draft'
           AND deleting_plan IS DISTINCT FROM OLD.plan_id::text THEN
            RAISE EXCEPTION '计划已进入 %，候选计划项不可删除', plan_status
                USING ERRCODE = '23514';
        END IF;

        IF EXISTS (
            SELECT 1 FROM core.candidate_plan_item i
             WHERE OLD.id = ANY (i.depends_on_item_ids)
        ) THEN
            RAISE EXCEPTION '候选计划项 % 仍被其他条目依赖', OLD.id
                USING ERRCODE = '23514';
        END IF;

        RETURN OLD;
    END IF;

    SELECT status, matter_id INTO plan_status, plan_matter
      FROM core.candidate_plan
     WHERE id = NEW.plan_id;

    IF NOT FOUND THEN
        IF TG_OP = 'UPDATE' THEN
            RETURN NEW;
        END IF;
        RAISE EXCEPTION '候选计划 % 不存在', NEW.plan_id
            USING ERRCODE = '23503';
    END IF;

    IF plan_status <> 'draft' THEN
        RAISE EXCEPTION '计划已进入 %，候选计划项不可修改', plan_status
            USING ERRCODE = '23514';
    END IF;

    IF NEW.requirement_id IS NOT NULL THEN
        SELECT matter_id INTO req_matter
          FROM core.requirement
         WHERE id = NEW.requirement_id;

        IF NOT FOUND THEN
            RAISE EXCEPTION '要求 % 不存在', NEW.requirement_id
                USING ERRCODE = '23503';
        END IF;

        IF req_matter IS DISTINCT FROM plan_matter THEN
            RAISE EXCEPTION '要求 % 不属于事项 %', NEW.requirement_id, plan_matter
                USING ERRCODE = '23514';
        END IF;
    END IF;

    IF NEW.id = ANY (NEW.depends_on_item_ids) THEN
        RAISE EXCEPTION '候选计划项 % 不能依赖自身', NEW.id
            USING ERRCODE = '23514';
    END IF;

    SELECT d.id INTO invalid_id
      FROM unnest(NEW.depends_on_item_ids) AS d(id)
     WHERE NOT EXISTS (
         SELECT 1 FROM core.candidate_plan_item i
          WHERE i.id = d.id AND i.plan_id = NEW.plan_id
     )
     LIMIT 1;

    IF FOUND THEN
        RAISE EXCEPTION '候选计划项依赖 % 不在同一计划内', invalid_id
            USING ERRCODE = '23514';
    END IF;

    IF TG_OP = 'UPDATE' AND NEW.plan_id IS DISTINCT FROM OLD.plan_id THEN
        IF EXISTS (
            SELECT 1 FROM core.candidate_plan_item i
             WHERE OLD.id = ANY (i.depends_on_item_ids)
        ) THEN
            RAISE EXCEPTION '候选计划项 % 仍被其他条目依赖，不能移动', OLD.id
                USING ERRCODE = '23514';
        END IF;
    END IF;

    RETURN NEW;
END $$;
