import { useState } from 'react';
import type { ReactElement } from 'react';

import { useAsyncData } from '../../kernel/hooks/useAsyncData';
import { EmptyState } from '../../kernel/ui/EmptyState';
import { ErrorState } from '../../kernel/ui/ErrorState';
import { LoadingBlock } from '../../kernel/ui/Loading';
import { listDemoItems } from './api';
import './__module_name__.css';

/**
 * 模板页面：加载 / 错误 / 空态三件套已经接好，替换数据源即可。
 * 生成脚本会把下面所有占位符替换成真实模块名。
 */
export default function __ModuleName__Page(): ReactElement {
  const [forceEmpty, setForceEmpty] = useState(false);
  const items = useAsyncData(
    () => (forceEmpty ? Promise.resolve([]) : listDemoItems()),
    [forceEmpty],
  );

  const data = items.data ?? [];

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1 className="page__title">__MODULE_TITLE__</h1>
          <p className="page__subtitle">
            这是 <code>src/modules/__module_name__/</code> 生成的脚手架：路由挂在{' '}
            <code>/__module_name__</code>，导航项已自动出现。
          </p>
        </div>
        <button type="button" className="btn btn--ghost" onClick={items.reload}>
          刷新
        </button>
      </header>

      <section className="card">
        <div className="card__header">
          <h2 className="card__title">三件套演示</h2>
          <label className="checkbox">
            <input
              type="checkbox"
              checked={forceEmpty}
              onChange={(event) => setForceEmpty(event.target.checked)}
            />
            模拟空数据
          </label>
        </div>

        {items.loading ? <LoadingBlock label="加载中…" /> : null}
        {!items.loading && items.error ? (
          <ErrorState error={items.error} onRetry={items.reload} />
        ) : null}
        {!items.loading && !items.error && data.length === 0 ? (
          <EmptyState
            glyph="📦"
            title="还没有数据"
            description="空态示例。真实模块里这里通常给一个「新建 / 导入」入口。"
          />
        ) : null}

        {data.length > 0 ? (
          <ul className="__module_name__-list">
            {data.map((item) => (
              <li key={item.id} className="__module_name__-item">
                <strong>{item.title}</strong>
                <span className="muted">{item.detail}</span>
              </li>
            ))}
          </ul>
        ) : null}
      </section>

      <section className="card">
        <h2 className="card__title">下一步</h2>
        <ol className="__module_name__steps">
          <li>
            改 <code>api.ts</code>：把 <code>listDemoItems</code> 换成真实接口。
          </li>
          <li>
            改本页面：套用 <code>kernel/ui</code> 的组件，保持三件套齐全。
          </li>
          <li>
            改 <code>index.ts</code>：<code>nav.order</code> 决定导航排序，
            <code>requiresSpace</code> 决定是否要求 space 上下文。
          </li>
          <li>跑 pnpm typecheck 与 pnpm build。</li>
        </ol>
      </section>
    </div>
  );
}