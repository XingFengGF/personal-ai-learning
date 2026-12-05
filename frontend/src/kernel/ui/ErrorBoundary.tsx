/**
 * 渲染期错误边界（class 组件是 React 目前唯一支持 componentDidCatch 的写法）。
 *
 * 两处使用：
 * 1. ``App`` 外层：捕获「模块清单校验失败」（开发模式）并展示可读清单；
 * 2. ``ModuleOutlet`` 内层：单个模块崩溃不影响其他模块，切走路由即恢复。
 */
import { Component } from 'react';
import type { ErrorInfo, ReactNode } from 'react';

import { ModuleRegistryError } from '../modules/registry';

interface ErrorBoundaryProps {
  children: ReactNode;
  title?: string;
  hint?: string;
  /** 变化时自动清空错误状态（通常传 location.pathname）。 */
  resetKey?: string;
}

interface ErrorBoundaryState {
  error: Error | null;
  resetKey: string | undefined;
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  override state: ErrorBoundaryState = { error: null, resetKey: undefined };

  static getDerivedStateFromError(error: Error): Partial<ErrorBoundaryState> {
    return { error };
  }

  static getDerivedStateFromProps(
    props: ErrorBoundaryProps,
    state: ErrorBoundaryState,
  ): Partial<ErrorBoundaryState> | null {
    if (props.resetKey !== state.resetKey) {
      return { error: null, resetKey: props.resetKey };
    }
    return null;
  }

  override componentDidCatch(error: Error, info: ErrorInfo): void {
    // 生产环境这里可接上报；开发时打控制台足够。
    console.error('[ErrorBoundary]', error, info.componentStack);
  }

  private readonly handleReset = (): void => {
    this.setState({ error: null });
  };

  override render(): ReactNode {
    const { error } = this.state;
    if (error === null) return this.props.children;

    const isManifestError = error instanceof ModuleRegistryError;

    return (
      <div className="crash">
        <div className="crash__card">
          <span className="crash__glyph" aria-hidden="true">
            {isManifestError ? '🧩' : '💥'}
          </span>
          <h1 className="crash__title">
            {isManifestError ? '前端模块清单校验失败' : (this.props.title ?? '页面出错了')}
          </h1>
          <p className="crash__text">
            {isManifestError
              ? '开发模式不允许坏模块静默通过。修好下面列出的文件后保存即可（Vite 会自动刷新）。'
              : (this.props.hint ?? '可以重试；如果反复出现，请查看控制台堆栈。')}
          </p>

          {isManifestError ? (
            <ul className="crash__issues">
              {error.issues.map((issue, index) => (
                <li key={`${issue.path}-${index}`}>
                  <code>{issue.path}</code>
                  <span>{issue.message}</span>
                </li>
              ))}
            </ul>
          ) : (
            <pre className="crash__stack">{error.message}</pre>
          )}

          <div className="crash__actions">
            <button type="button" className="btn btn--primary" onClick={this.handleReset}>
              重试
            </button>
            <button
              type="button"
              className="btn btn--ghost"
              onClick={() => window.location.assign('/')}
            >
              返回首页
            </button>
          </div>
        </div>
      </div>
    );
  }
}