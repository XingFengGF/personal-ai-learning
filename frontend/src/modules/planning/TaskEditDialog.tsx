import { useState } from 'react';
import type { FormEvent, ReactElement } from 'react';

import { TASK_EDIT_STATUS_OPTIONS, fromDateTimeLocal, taskTypeMeta, toDateTimeLocal } from './format';
import { PlanningModal } from './PlanningModal';
import type { Task, TaskPatchPayload } from './types';

interface TaskEditDialogProps {
  task: Task;
  submitting: boolean;
  onCancel: () => void;
  onConfirm: (patch: TaskPatchPayload) => void;
}

/**
 * 「编辑任务」弹窗。
 *
 * 只能改后端 ``TaskPatch`` 声明过的字段：title / due_at / status
 * （任务类型不可改，所以这里只读展示）。
 */
export function TaskEditDialog({
  task,
  submitting,
  onCancel,
  onConfirm,
}: TaskEditDialogProps): ReactElement {
  const [title, setTitle] = useState(task.title);
  const [dueAt, setDueAt] = useState(toDateTimeLocal(task.due_at));
  const [status, setStatus] = useState(task.status);
  const [error, setError] = useState<string | null>(null);

  const type = taskTypeMeta(task.task_type);

  const handleSubmit = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    if (submitting) return;
    const cleanTitle = title.trim();
    if (!cleanTitle) {
      setError('任务标题不能为空。');
      return;
    }
    if (dueAt.trim() !== '' && fromDateTimeLocal(dueAt) === null) {
      setError('截止时间格式不正确。');
      return;
    }
    setError(null);
    onConfirm({
      title: cleanTitle,
      due_at: fromDateTimeLocal(dueAt),
      status,
    });
  };

  return (
    <PlanningModal
      title="编辑任务"
      subtitle={`类型固定为「${type.label}」，后端 TaskPatch 不支持修改任务类型。`}
      onClose={onCancel}
      footer={
        <>
          <button type="button" className="btn btn--ghost" onClick={onCancel} disabled={submitting}>
            取消
          </button>
          <button
            type="submit"
            form="pl-task-edit-form"
            className="btn btn--primary"
            disabled={submitting}
          >
            {submitting ? '保存中…' : '保存'}
          </button>
        </>
      }
    >
      <form id="pl-task-edit-form" className="stack" onSubmit={handleSubmit}>
        <div className="field">
          <label htmlFor="pl-edit-title">标题</label>
          <input
            id="pl-edit-title"
            className="input"
            value={title}
            maxLength={300}
            disabled={submitting}
            onChange={(event) => setTitle(event.target.value)}
          />
        </div>

        <div className="field">
          <label htmlFor="pl-edit-due">截止时间（留空 = 不限时）</label>
          <input
            id="pl-edit-due"
            className="input"
            type="datetime-local"
            value={dueAt}
            disabled={submitting}
            onChange={(event) => setDueAt(event.target.value)}
          />
          <span className="field__hint">按本地时区输入，提交时转成 UTC ISO 时间。</span>
        </div>

        <div className="field">
          <label htmlFor="pl-edit-status">状态</label>
          <select
            id="pl-edit-status"
            className="select"
            value={status}
            disabled={submitting}
            onChange={(event) => setStatus(event.target.value)}
          >
            {TASK_EDIT_STATUS_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </div>

        {error ? (
          <p className="field__error" role="alert">
            {error}
          </p>
        ) : null}
      </form>
    </PlanningModal>
  );
}