import type { ReactElement } from 'react';
import { Link } from 'react-router-dom';

export function NotFoundPage(): ReactElement {
  return (
    <div className="page page--narrow">
      <div className="card">
        <h1 className="card__title">页面不存在</h1>
        <p className="card__subtitle">
          这个地址没有对应的模块路由。可能是链接过期，或模块已被移除。
        </p>
        <Link to="/" className="btn btn--primary">
          回到首页
        </Link>
      </div>
    </div>
  );
}