-- 004_trigger_question_scope.sql —— 作答题目可见性校验（项目书 8.2）
--
-- 语义：一条作答事件里的 question_id，必须在该事件记录的
-- （学段 / space / 账号）上下文里可见，否则拒绝写入。
--
-- 与项目书伪代码的差异（诚实标注，见 docs/VERIFICATION.md 缺口表）：
--   项目书用的是 `questions.source_type`('public'|'space') + `visibility` +
--   `review_status`；实现里合并成一个 `scope`('public'|'space'|'personal') +
--   `status` 列（app/modules/questions/models.py）。本函数按**实现的列名**判定，
--   语义一一对应，未擅自加列：
--     source_type='public'    -> scope='public'   + stage_tag 匹配
--     source_type='space'     -> scope='space'    + 同 space_id
--     （实现新增的第 3 类）   -> scope='personal' + owner_user_id = NEW.user_id
--
-- stage_tag 在 attempt_events 上可空（v1 保留列）；公共题必须带学段，
-- 所以对公共题要求 NEW.stage_tag 非空且相等，空学段访问公共题一律拒绝。

CREATE OR REPLACE FUNCTION validate_question_scope() RETURNS TRIGGER AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
          FROM questions q
         WHERE q.id = NEW.question_id
           AND (
                (q.scope = 'public'
                    AND NEW.stage_tag IS NOT NULL
                    AND q.stage_tag = NEW.stage_tag
                    AND q.status = 'published')
             OR (q.scope = 'space'
                    AND q.space_id = NEW.space_id)
             OR (q.scope = 'personal'
                    AND q.owner_user_id = NEW.user_id)
           )
    ) THEN
        RAISE EXCEPTION
            '题目不在该 user/stage/space 上下文中可见：question_id=% space_id=% user_id=% stage_tag=%',
            NEW.question_id, NEW.space_id, NEW.user_id, NEW.stage_tag
            USING ERRCODE = '23514',
                  HINT = '公共题必须 stage_tag 匹配且已发布；space 题必须同 space；个人题必须本人';
    END IF;
    RETURN NEW;
END
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_attempt_question_scope ON attempt_events;

CREATE TRIGGER trg_attempt_question_scope
    BEFORE INSERT OR UPDATE ON attempt_events
    FOR EACH ROW
    EXECUTE FUNCTION validate_question_scope();