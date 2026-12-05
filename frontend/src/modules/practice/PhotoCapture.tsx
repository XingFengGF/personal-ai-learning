/**
 * 「拍照 / 选图」入口组件。
 *
 * 一个隐藏的 ``<input type="file" accept="image/*" capture="environment">`` +
 * 一个按钮：移动端 ``capture`` 直接调起后置相机，桌面端退化为文件选择框。
 * 选完图立刻上传为知识库图文材料，**并接着提交解析任务**（只上传不解析的话
 * 文档会停在 ``pending``，知识库里永远没有正文），不占用作答表单的提交流程，
 * 也不进离线队列。
 *
 * 三个状态分开反馈：上传中 → 提交解析中 → 解析排队 / 已完成 / 入队失败。
 */
import { useRef, useState } from 'react';
import type { ChangeEvent, ReactElement } from 'react';

import { useToast } from '../../kernel/ui/Toast';
import {
  describePhotoParseFeedback,
  describePhotoUploadError,
  PHOTO_ACCEPT,
  uploadPhoto,
} from './photo';
import type { PhotoParseFeedback } from './photo';

type PhotoPhase = 'idle' | 'uploading' | 'parsing';

interface PhotoCaptureProps {
  /** 上传成功后的回调（例如用于展示文档 id）。 */
  onUploaded?: (documentId: string) => void;
  /** 同一页面里多个入口时用于区分（无障碍名称）。 */
  label?: string;
}

export function PhotoCapture({
  onUploaded,
  label = '拍照 / 选图',
}: PhotoCaptureProps): ReactElement {
  const toast = useToast();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [phase, setPhase] = useState<PhotoPhase>('idle');
  const [error, setError] = useState<string | null>(null);
  const [parseFeedback, setParseFeedback] = useState<PhotoParseFeedback | null>(null);

  const busy = phase !== 'idle';

  const openPicker = (): void => {
    setError(null);
    setParseFeedback(null);
    inputRef.current?.click();
  };

  const handleChange = async (event: ChangeEvent<HTMLInputElement>): Promise<void> => {
    const input = event.target;
    const file = input.files?.[0] ?? null;
    // 清空 value：否则连续选同一张图不会触发 change。
    input.value = '';
    if (!file) return;

    setError(null);
    setParseFeedback(null);
    setPhase('uploading');
    try {
      const result = await uploadPhoto(file, {
        onDocumentCreated: () => setPhase('parsing'),
      });
      onUploaded?.(result.document.id);

      const feedback = describePhotoParseFeedback(result.parse, result.document);
      setParseFeedback(feedback);
      // 解析入队失败时文档已经存在，单独用 error 文案提示「需要重新解析」，不算上传失败。
      setError(feedback.tone === 'error' ? feedback.message : null);
      if (feedback.tone === 'success') toast.success(feedback.message);
      else if (feedback.tone === 'error') toast.error(feedback.message);
      else toast.info(feedback.message);
    } catch (uploadError) {
      const message = describePhotoUploadError(uploadError);
      setError(message);
      toast.error(message);
    } finally {
      setPhase('idle');
    }
  };

  const buttonLabel =
    phase === 'uploading' ? '上传中…' : phase === 'parsing' ? '提交解析…' : `📷 ${label}`;

  return (
    <div className="practice-photo">
      <input
        ref={inputRef}
        className="practice-photo__input"
        type="file"
        accept={PHOTO_ACCEPT}
        capture="environment"
        aria-label={label}
        onChange={(event) => void handleChange(event)}
      />
      <button
        type="button"
        className="btn btn--ghost btn--sm"
        onClick={openPicker}
        disabled={busy}
      >
        {buttonLabel}
      </button>
      <span className="practice-photo__hint muted">
        题目图片会作为图文材料存入知识库（JPEG / PNG，≤20 MB），上传后自动提交解析
      </span>
      {parseFeedback && parseFeedback.tone !== 'error' ? (
        <p
          className={`practice-photo__status practice-photo__status--${parseFeedback.tone}`}
          role="status"
        >
          {parseFeedback.message}
        </p>
      ) : null}
      {error ? (
        <p className="field__error" role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}