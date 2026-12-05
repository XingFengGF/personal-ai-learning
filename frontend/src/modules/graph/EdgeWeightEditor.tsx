import { useState } from 'react';
import type { FormEvent, ReactElement } from 'react';

import { useToast } from '../../kernel/ui/Toast';
import { isUuid } from '../../kernel/utils/uuid';
import { updateEdgeWeight } from './api';
import type { KnowledgeEdge } from './api';
import { errorMessage } from './errors';

interface EdgeWeightEditorProps {
  /** 从 ``/graph?edge=<uuid>`` 带进来的预填值（可空）。 */
  initialEdgeId?: string;
  /** 保存成功后的回调（例如刷新先修链或者只是留个日志点）。 */
  onSaved?: (edge: KnowledgeEdge) => void;
}

/**
 * 边权重编辑（仅 admin / teacher / owner 可见，鉴权在调用方）。
 *
 * 后端 ``POST /knowledge/graph/edges/{id}/weight`` 只认 **edge id**，
 * 而 knowledge 模块没有「列出边」的接口，所以这里必须由用户提供
 * ``knowledge_edges.id``（导入记录 / 数据库 / 运维脚本里能拿到）。
 * 页面明确写出这一点，避免用户以为漏了功能。
 */
export function EdgeWeightEditor({ initialEdgeId = '', onSaved }: EdgeWeightEditorProps): ReactElement {
  const toast = useToast();
  const [edgeId, setEdgeId] = useState(initialEdgeId);
  const [weight, setWeight] = useState('50');
  const [saving, setSaving] = useState(false);
  const [fieldError, setFieldError] = useState<string | null>(null);

  const handleSubmit = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    void save();
  };

  const save = async (): Promise<void> => {
    const trimmed = edgeId.trim();
    if (!isUuid(trimmed)) {
      setFieldError('边 ID 必须是 8-4-4-4-12 的 UUID（knowledge_edges.id）。');
      return;
    }
    const parsed = Number(weight);
    if (!Number.isFinite(parsed)) {
      setFieldError('权重必须是数字。');
      return;
    }
    if (parsed < 0 || parsed > 100) {
      setFieldError('权重必须在 0–100 之间。');
      return;
    }

    setFieldError(null);
    setSaving(true);
    try {
      const updated = await updateEdgeWeight(trimmed, parsed);
      toast.success(`边权重已保存：${updated.id.slice(0, 8)}… → ${updated.weight}`);
      onSaved?.(updated);
    } catch (error) {
      // ``displayMessage`` 会带上后端 code，例如：
      // 「该接口需要 admin / teacher / owner 角色（write_requires_role）」
      toast.error(errorMessage(error, '保存边权重失败'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <form className="graph-weight" onSubmit={handleSubmit}>
      <div className="graph-weight__fields">
        <div className="field graph-weight__edge">
          <label htmlFor="graph-edge-id">边 ID（knowledge_edges.id）</label>
          <input
            id="graph-edge-id"
            className="input mono"
            placeholder="例如 3f0a1c9e-…-9d2b7c4e1a05"
            value={edgeId}
            disabled={saving}
            onChange={(event) => setEdgeId(event.target.value)}
          />
        </div>
        <div className="field graph-weight__value">
          <label htmlFor="graph-edge-weight">权重（0–100）</label>
          <input
            id="graph-edge-weight"
            className="input"
            type="number"
            min={0}
            max={100}
            step={1}
            inputMode="numeric"
            value={weight}
            disabled={saving}
            onChange={(event) => setWeight(event.target.value)}
          />
        </div>
        <button type="submit" className="btn btn--primary" disabled={saving}>
          {saving ? '保存中…' : '保存权重'}
        </button>
      </div>

      {fieldError ? (
        <p className="field__error" role="alert">
          {fieldError}
        </p>
      ) : null}

      <p className="graph-weight__hint">
        权重越大表示先修关系越强（后端 <code>EdgeWeightUpdate</code> 校验 0–100）。
        后端暂未提供「列出边」的接口，边 ID 需从导入记录或数据库里取；
        也可以直接访问 <code>/graph?edge=&lt;uuid&gt;</code> 预填。
      </p>
    </form>
  );
}