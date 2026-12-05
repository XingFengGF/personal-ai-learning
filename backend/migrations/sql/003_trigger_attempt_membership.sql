-- 003_trigger_attempt_membership.sql —— 作答事件的成员校验（项目书 8.2）
--
-- 应用层已经由 EvidenceEventStore 调 IdentityService.ensure_member 校验；
-- 这一层是**纵深防御**：绕过应用直连数据库插入非法 space_id/user_id 必须失败
-- （16.3「触发器拦截率 100%」）。
--
-- 只允许 BEFORE INSERT：attempt_events 是只追加表，项目书也只要求 INSERT。
-- 追加 UPDATE 保护会挡住合法的更正事件写入路径吗？不会——更正事件是新的
-- INSERT（corrects_attempt_id 指向旧行），旧行永不被改写。

CREATE OR REPLACE FUNCTION validate_space_id() RETURNS TRIGGER AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
          FROM space_memberships m
         WHERE m.space_id = NEW.space_id
           AND m.user_id = NEW.user_id
           AND m.status = 'active'
    ) THEN
        RAISE EXCEPTION
            'attempt_events 需要 active space membership：space_id=% user_id=%',
            NEW.space_id, NEW.user_id
            USING ERRCODE = '23514',
                  HINT = '先加入 space（membership.status=active），或不要把账号级数据写成 space 事件';
    END IF;
    RETURN NEW;
END
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_attempt_membership ON attempt_events;

CREATE TRIGGER trg_attempt_membership
    BEFORE INSERT ON attempt_events
    FOR EACH ROW
    EXECUTE FUNCTION validate_space_id();