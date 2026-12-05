ALTER TABLE core.task
    ALTER COLUMN plan_item_id DROP NOT NULL,
    ADD COLUMN follow_up text,
    ADD CONSTRAINT ck_task_followup_link CHECK (
        plan_item_id IS NOT NULL OR (follow_up IS NOT NULL AND length(btrim(follow_up)) > 0)
    );

CREATE OR REPLACE FUNCTION core.check_task_links() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    plan_matter uuid;
    plan_status core.plan_status;
    item_plan   uuid;
    owner_id    uuid;
    relink      boolean := false;
BEGIN
    IF TG_OP = 'INSERT' THEN
        relink := true;
    ELSE
        relink := NEW.matter_id IS DISTINCT FROM OLD.matter_id
            OR NEW.plan_id IS DISTINCT FROM OLD.plan_id
            OR NEW.plan_item_id IS DISTINCT FROM OLD.plan_item_id
            OR NEW.executor_id IS DISTINCT FROM OLD.executor_id;
    END IF;

    IF relink THEN
        SELECT matter_id, status INTO plan_matter, plan_status
          FROM core.candidate_plan
         WHERE id = NEW.plan_id;

        IF NOT FOUND THEN
            RAISE EXCEPTION '任务引用的候选计划 % 不存在', NEW.plan_id
                USING ERRCODE = '23503';
        END IF;

        IF plan_status <> 'confirmed' THEN
            RAISE EXCEPTION '候选计划 % 未确认，不能写入正式任务', NEW.plan_id
                USING ERRCODE = '23514';
        END IF;

        IF plan_matter IS DISTINCT FROM NEW.matter_id THEN
            RAISE EXCEPTION '任务事项 % 与候选计划事项 % 不一致',
                NEW.matter_id, plan_matter
                USING ERRCODE = '23514';
        END IF;

        IF NEW.plan_item_id IS NOT NULL THEN
            SELECT plan_id INTO item_plan
              FROM core.candidate_plan_item
             WHERE id = NEW.plan_item_id;

            IF NOT FOUND THEN
                RAISE EXCEPTION '任务引用的候选计划项 % 不存在', NEW.plan_item_id
                    USING ERRCODE = '23503';
            END IF;

            IF item_plan IS DISTINCT FROM NEW.plan_id THEN
                RAISE EXCEPTION '候选计划项 % 不属于计划 %', NEW.plan_item_id, NEW.plan_id
                    USING ERRCODE = '23514';
            END IF;
        END IF;

        SELECT w.owner_id INTO owner_id
          FROM core.matter m
          JOIN core.workspace w ON w.id = m.workspace_id
         WHERE m.id = NEW.matter_id;

        IF owner_id IS DISTINCT FROM NEW.executor_id THEN
            RAISE EXCEPTION '执行人 % 不是事项 % 的工作区所有者', NEW.executor_id, NEW.matter_id
                USING ERRCODE = '23514';
        END IF;
    END IF;

    RETURN NEW;
END $$;
