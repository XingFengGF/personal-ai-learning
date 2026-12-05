import { useState } from 'react';
import type { FormEvent, ReactElement } from 'react';

import { formatDateTime } from './format';
import { PlanningModal } from './PlanningModal';
import type { Task } from './types';

/** 快捷时长（秒）：5 / 10 / 15 / 25 / 45 分钟。 */
const QUICK_SECONDS = [300, 600, 900, 1500, 2700];

interface TaskCompleteDialogProps {
  task: Task;
  submitting: boolean;
  onCancel: () => void;
  /** ``durationSec === null`` 表示不记录耗时直接完成。 */
  onConfirm: (durationSec: number | null) => void;
}

/**
 * 「完成任务」弹窗：耗时以**秒**为单位填写，可留空。
 *
 * 确认后会把 ``duration_sec`` 放进 ``POST /planning/tasks/{id}/complete`` 的 body
 * （见 ``api.completeTask``），后端据此写当天容量账本的 ``used_minutes`` 并更新耗时 EMA。
 */
export function TaskCompleteDialog({
  task,
  submitting,
  onCancel,
  onConfirm,
}: TaskCompleteDialogProps): ReactElement {
  const [seconds, setSeconds] = useState('');
  const [skip, setSkip] = useState(false);

  const trimmed = seconds.trim();
  const parsed = Number(trimmed);
  const invalid =
    !skip && trimmed !== '' && (!Number.isFinite(parsed) || parsed < 0 || parsed > 86_400);
  const minutes = Number.isFinite(parsed) && parsed > 0 ? Math.round(parsed / 60) : 0;

  const handleSubmit = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    if (invalid || submitting) return;
    const value = skip || trimmed === '' ? null : Math.max(0, Math.round(parsed));
    onConfirm(value);
  };

  return (
    <PlanningModal
      title="完成任务"
      subtitle={`${task.title} · 截止 ${formatDateTime(task.due_at)}`}
      onClose={onCancel}
      footer={
        <>
          <button type="button" className="btn btn--ghost" onClick={onCancel} disabled={submitting}>
            取消
          </button>
          <button
            type="submit"
            form="pl-complete-form"
            className="btn btn--primary"
            disabled={submitting || invalid}
          >
            {submitting ? '提交中…' : '确认完成'}
          </button>
        </>
      }
    >
      <form id="pl-complete-form" className="stack" onSubmit={handleSubmit}>
        <div className="field">
          <label htmlFor="pl-complete-seconds">本次耗时（秒）</label>
          <input
            id="pl-complete-seconds"
            className="input"
            type="number"
            inputMode="numeric"
            min={0}
            max={86400}
            step={1}
            placeholder="例如 900（15 分钟）；留空表示不记录"
            value={seconds}
            disabled={skip || submitting}
            onChange={(event) => {
              setSeconds(event.target.value);
              if (skip) setSkip(false);
            }}
          />
          <span className="field__hint">
            {skip
              ? '已选择不记录耗时：任务照常完成，容量账本不变。'
              : seconds === ''
                ? '耗时用于把已用分钟写进当天容量账本；不填也能完成。'
                : invalid
                  ? '请输入 0～86400 之间的秒数。'
                  : `≈ ${minutes} 分钟（后端按分钟计入 used_minutes）`}
          </span>
        </div>

        <div className="row pl-quick">
          {QUICK_SECONDS.map((value) => (
            <button
              key={value}
              type="button"
              className={`btn btn--ghost btn--sm${seconds === String(value) && !skip ? ' is-on' : ''}`}
              disabled={submitting}
              onClick={() => {
                setSeconds(String(value));
                setSkip(false);
              }}
            >
              {value / 60} 分钟
            </button>
          ))}
        </div>

        <label className="checkbox">
          <input
            type="checkbox"
            checked={skip}
            disabled={submitting}
            onChange={(event) => {
              setSkip(event.target.checked);
              if (event.target.checked) setSeconds('');
            }}
          />
          <span>不记录耗时，直接标记完成</span>
        </label>
      </form>
    </PlanningModal>
  );
}