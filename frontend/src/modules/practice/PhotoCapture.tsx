/**
 * 「拍照 / 选图」入口组件。
 *
 * 一个隐藏的 ``<input type="file" accept="image/*" capture="environment">`` +
 * 一个按钮：移动端 ``capture`` 直接调起后置相机，桌面端退化为文件选择框。
 * 选完图立刻上传为知识库图文材料，不占用作答表单的提交流程，也不进离线队列。
 */
import { useRef, useState } from 'react';
import type { ChangeEvent, ReactElement } from 'react';

import { useToast } from '../../kernel/ui/Toast';
import { describePhotoUploadError, PHOTO_ACCEPT, uploadPhoto } from './photo';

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
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const openPicker = (): void => {
    setError(null);
    inputRef.current?.click();
  };

  const handleChange = async (event: ChangeEvent<HTMLInputElement>): Promise<void> => {
    const input = event.target;
    const file = input.files?.[0] ?? null;
    // 清空 value：否则连续选同一张图不会触发 change。
    input.value = '';
    if (!file) return;

    setUploading(true);
    setError(null);
    try {
      const document = await uploadPhoto(file);
      toast.success(
        document.reused
          ? '这张图片此前已上传（按 sha256 去重），解析完成后可在知识库查看'
          : '已上传，解析完成后可在知识库查看',
      );
      onUploaded?.(document.id);
    } catch (uploadError) {
      const message = describePhotoUploadError(uploadError);
      setError(message);
      toast.error(message);
    } finally {
      setUploading(false);
    }
  };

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
        disabled={uploading}
      >
        {uploading ? '上传中…' : `📷 ${label}`}
      </button>
      <span className="practice-photo__hint muted">
        题目图片会作为图文材料存入知识库（JPEG / PNG，≤20 MB）
      </span>
      {error ? (
        <p className="field__error" role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}