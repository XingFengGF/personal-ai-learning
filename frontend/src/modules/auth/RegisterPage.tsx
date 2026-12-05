import { useState } from 'react';
import type { FormEvent, ReactElement } from 'react';
import { Link } from 'react-router-dom';

import { ApiError } from '../../kernel/api/client';
import { useAuth } from '../../kernel/auth/useAuth';
import { useToast } from '../../kernel/ui/Toast';
import './auth.css';

/** 与后端 ``identity/schemas.py`` 的 ``display_name`` 上限（120）对齐。 */
const DISPLAY_NAME_MAX = 120;

export default function RegisterPage(): ReactElement {
  const { register, status } = useAuth();
  const toast = useToast();

  const [email, setEmail] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [createdEmail, setCreatedEmail] = useState<string | null>(null);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    if (submitting) return;
    setFormError(null);

    const trimmedEmail = email.trim();
    if (!trimmedEmail) {
      setFormError('请填写邮箱。');
      return;
    }
    if (password.length < 8) {
      setFormError('密码至少 8 位。');
      return;
    }
    if (password !== confirm) {
      setFormError('两次输入的密码不一致。');
      return;
    }
    if (displayName.trim().length > DISPLAY_NAME_MAX) {
      setFormError(`昵称最多 ${DISPLAY_NAME_MAX} 个字符。`);
      return;
    }

    setSubmitting(true);
    try {
      const user = await register({
        email: trimmedEmail,
        password,
        ...(displayName.trim() ? { display_name: displayName.trim() } : {}),
      });
      setCreatedEmail(user.email);
      toast.success('账号已创建，需管理员激活');
    } catch (error) {
      setFormError(error instanceof ApiError ? error.displayMessage : '注册失败');
    } finally {
      setSubmitting(false);
    }
  };

  if (createdEmail !== null) {
    return (
      <div className="auth auth--single">
        <div className="auth-card">
          <span className="auth-card__glyph" aria-hidden="true">
            ✅
          </span>
          <h1 className="auth-card__title">账号已创建</h1>
          <p className="muted">
            <strong>{createdEmail}</strong> 账号已创建，需管理员激活；激活后登录可创建学习空间并选择学段。
          </p>
          <div className="notice">
            <p>
              账号默认 <code>is_active=false</code>，激活前登录会返回{' '}
              <code>account_inactive</code>。
            </p>
            <p className="muted">
              下一步：请平台管理员在「管理 → 用户激活」里激活这个账号；激活后回到登录页登录，
              首次进入会引导你创建学习空间并选择学段。
            </p>
          </div>
          <Link to="/login" className="btn btn--primary btn--block">
            去登录
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="auth auth--single">
      <form className="auth-card" onSubmit={(event) => void handleSubmit(event)} noValidate>
        <header className="auth-card__header">
          <h2 className="auth-card__title">注册</h2>
          <p className="muted">创建账号后由管理员激活；激活前无法登录业务接口。</p>
        </header>

        {formError ? (
          <p className="auth-card__error" role="alert">
            {formError}
          </p>
        ) : null}

        <div className="field">
          <label htmlFor="reg-email">邮箱</label>
          <input
            id="reg-email"
            className="input"
            type="email"
            autoComplete="email"
            placeholder="you@example.com"
            value={email}
            disabled={submitting}
            onChange={(event) => setEmail(event.target.value)}
          />
        </div>

        <div className="field">
          <label htmlFor="reg-name">昵称（可选）</label>
          <input
            id="reg-name"
            className="input"
            autoComplete="nickname"
            placeholder="例如：小林"
            value={displayName}
            maxLength={DISPLAY_NAME_MAX}
            disabled={submitting}
            onChange={(event) => setDisplayName(event.target.value)}
          />
        </div>

        <div className="field">
          <label htmlFor="reg-password">密码</label>
          <input
            id="reg-password"
            className="input"
            type="password"
            autoComplete="new-password"
            placeholder="至少 8 位"
            value={password}
            disabled={submitting}
            onChange={(event) => setPassword(event.target.value)}
          />
          <span className="field__hint">后端用 bcrypt 存哈希，密码不会明文落库。</span>
        </div>

        <div className="field">
          <label htmlFor="reg-confirm">确认密码</label>
          <input
            id="reg-confirm"
            className="input"
            type="password"
            autoComplete="new-password"
            placeholder="再输一次"
            value={confirm}
            disabled={submitting}
            onChange={(event) => setConfirm(event.target.value)}
          />
        </div>

        <button type="submit" className="btn btn--primary btn--block" disabled={submitting}>
          {submitting ? '提交中…' : '创建账号'}
        </button>

        <p className="auth-card__foot">
          已有账号？<Link to="/login">去登录</Link>
          {status === 'authenticated' ? <span className="muted">（当前已登录）</span> : null}
        </p>
      </form>
    </div>
  );
}