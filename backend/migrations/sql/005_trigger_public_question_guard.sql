-- 005_trigger_public_question_guard.sql —— 公共题库写保护（项目书 16.3）
--
-- 目标：「公共题库被应用层写操作污染 0 起」。应用层的门禁是
-- QuestionBankService._assert_can_edit（仅平台管理员可维护公共题），这一层是
-- 数据库兜底，防的是**绕过服务层**的脚本/迁移/后台直连：
--
--   * DELETE 公共题           —— 一律拒绝（公共题只能 status='archived' 退役）；
--   * 改写身份/归属列          —— 拒绝：id / scope / space_id / owner_user_id /
--                               stage_tag / created_by，防止把公共题改造成
--                               私有题或换学段「洗」进别的课程上下文。
--
-- 允许的更新：题干、选项、答案、状态、版本等**内容与审核字段**——平台管理员
-- 的日常维护与审核发布必须能走通（app/modules/questions/service.py 的
-- publish_contribution 会写公共题）。所以这里不是「全部冻结」，而是
-- 「身份列冻结 + 删除禁止」。
--
-- 逃生阀：需要做数据修复时，在同一连接/事务里执行
--     SET LOCAL app.allow_public_question_admin = 'on';
-- 触发器的判断读这个 GUC，默认 off。该开关只影响当前事务，无法被应用侧
-- 误触发（应用代码里没有设置它的路径，check_boundaries 也不允许模块写 GUC）。
--
-- 已知局限（写进 docs/VERIFICATION.md）：这不能证明「物理无写入路径」，
-- 只是把最危险的越权形态（改归属、删公共题）变成数据库错误。

CREATE OR REPLACE FUNCTION guard_public_questions() RETURNS TRIGGER AS $$
DECLARE
    allow_admin text := COALESCE(current_setting('app.allow_public_question_admin', true), 'off');
BEGIN
    IF allow_admin = 'on' THEN
        IF TG_OP = 'DELETE' THEN
            RETURN OLD;
        END IF;
        RETURN NEW;
    END IF;

    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION '公共题不允许删除：question_id=%（请改为 status=archived）', OLD.id
            USING ERRCODE = '42501';
    END IF;

    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.scope IS DISTINCT FROM OLD.scope
       OR NEW.space_id IS DISTINCT FROM OLD.space_id
       OR NEW.owner_user_id IS DISTINCT FROM OLD.owner_user_id
       OR NEW.stage_tag IS DISTINCT FROM OLD.stage_tag
       OR NEW.created_by IS DISTINCT FROM OLD.created_by
    THEN
        RAISE EXCEPTION '公共题的身份/归属列只读：question_id=%', OLD.id
            USING ERRCODE = '42501',
                  HINT = '确需修复请在同一事务 SET LOCAL app.allow_public_question_admin = ''on''';
    END IF;

    RETURN NEW;
END
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_public_questions_guard ON questions;

-- UPDATE OF 只在这些列被点名时触发，避免每次状态变更都跑一遍函数。
CREATE TRIGGER trg_public_questions_guard
    BEFORE UPDATE OF id, scope, space_id, owner_user_id, stage_tag, created_by
        ON questions
    FOR EACH ROW
    WHEN (OLD.scope = 'public')
    EXECUTE FUNCTION guard_public_questions();

DROP TRIGGER IF EXISTS trg_public_questions_no_delete ON questions;

CREATE TRIGGER trg_public_questions_no_delete
    BEFORE DELETE ON questions
    FOR EACH ROW
    WHEN (OLD.scope = 'public')
    EXECUTE FUNCTION guard_public_questions();