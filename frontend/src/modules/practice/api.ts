/**
 * practice 模块的数据获取。
 *
 * 刻意不 import ``modules/questions/api``：feature 模块之间不互相依赖，
 * 各自只依赖 kernel。题目列表/详情这两个只读调用重复 10 行，换来的是
 * 「删掉某个模块不会牵连另一个模块」。
 */
import { api } from '../../kernel/api/client';
import { createUuid } from '../../kernel/utils/uuid';
import type {
  AttemptAnswer,
  AttemptAnswerPayload,
  AttemptCreatePayload,
  AttemptEvent,
  KnowledgeStateList,
  Question,
  QuestionList,
} from '../../kernel/api/types';

/**
 * 学生视图：后端的 ``view=student`` 会把 ``answer`` / ``solution_steps`` 脱敏。
 * 练习页一律用它取题——标准答案不能出现在取题响应里，否则「提交后再判分」的
 * 证据口径形同虚设，用户也能在提交前逐键试错。
 */
const STUDENT_VIEW = { view: 'student' } as const;

/** ``GET /questions/?view=student``（练手选题用，取少量即可）。 */
export function listPracticeQuestions(limit = 10): Promise<QuestionList> {
  return api.get<QuestionList>('/questions/', {
    query: { limit, offset: 0, ...STUDENT_VIEW },
  });
}

/** ``GET /questions/{id}?view=student`` */
export function getPracticeQuestion(questionId: string): Promise<Question> {
  return api.get<Question>(`/questions/${encodeURIComponent(questionId)}`, {
    query: STUDENT_VIEW,
  });
}

/**
 * ``GET /questions/?knowledge_point_id=...``——到期复习任务只带 ``knowledge_point_id``
 * （见下方 :func:`readDueReview` 的字段核对说明），用它换一道该知识点的题来复测。
 */
export function listQuestionsForKnowledgePoint(
  knowledgePointId: string,
  limit = 1,
): Promise<QuestionList> {
  return api.get<QuestionList>('/questions/', {
    query: { knowledge_point_id: knowledgePointId, limit, offset: 0, ...STUDENT_VIEW },
  });
}

/**
 * ``POST /attempts``——唯一写入口（后端 EvidenceEventStore）。
 * 后端路由是 ``@router.post("")``，因此不带尾斜杠。
 */
export function submitAttempt(payload: AttemptCreatePayload): Promise<AttemptEvent> {
  return api.post<AttemptEvent>('/attempts', payload);
}

/**
 * ``POST /attempts`` 的服务端判分路径：只提交 ``submitted_answer``，不提交
 * ``is_correct``。判分、证据类型与独立与否都由后端决定，前端只展示返回值。
 */
export function submitGradedAttempt(payload: AttemptAnswerPayload): Promise<AttemptAnswer> {
  return api.post<AttemptAnswer>('/attempts', payload);
}

/** ``GET /attempts/states/knowledge?knowledge_point_ids=a,b`` */
export function listStatesFor(knowledgePointIds: readonly string[]): Promise<KnowledgeStateList> {
  return api.get<KnowledgeStateList>('/attempts/states/knowledge', {
    query: { knowledge_point_ids: knowledgePointIds },
  });
}

// ------------------------------------------------------- 拍题 / 图文材料（ingestion）

/**
 * ``POST /ingestion/documents`` 的请求体（后端 ``DocumentCreateRequest``，``extra="forbid"``）：
 * ``name`` 1..512、``mime`` ≤128、``content_base64`` 为纯 base64（不带 ``data:`` 前缀）。
 */
export interface CreateDocumentInput {
  name: string;
  mime: string;
  content_base64: string;
  metadata?: Record<string, unknown>;
}

/** ``DocumentOut`` 中前端用得到的字段（后端还返回 sha256 / 时间戳等）。 */
export interface IngestionDocument {
  id: string;
  name: string;
  mime: string;
  size_bytes: number;
  status: string;
  storage_uri: string | null;
  /** 同 space 下 sha256 命中已有文档时为 true（后端去重，不重复落库）。 */
  reused: boolean;
}

/**
 * 上传一张题目图片（拍照 / 相册）为图文材料。
 *
 * 走的是知识库同一条 ingestion 通道：后端按 ``parse_upload.mime_whitelist``
 * 只接受 ``image/jpeg`` / ``image/png``，超过 ``max_bytes``（默认 20 MB）报 413。
 * base64 会让体积膨胀约 1.33 倍，上传给更长超时（默认 20s 对慢速链路偏紧）。
 */
export function createIngestionDocument(input: CreateDocumentInput): Promise<IngestionDocument> {
  return api.post<IngestionDocument>('/ingestion/documents', input, {
    timeoutMs: 60_000,
  });
}

/**
 * ``POST /ingestion/documents/{document_id}/parse`` 的响应（后端 ``ParseSubmitOut``，202）。
 * ``status`` 是解析任务当前状态（新建任务通常是 ``queued``）。
 */
export interface ParseSubmitResult {
  task_id: string;
  channel: string;
  status: string;
}

/**
 * 让解析管线真正跑起来。
 *
 * ``POST /ingestion/documents`` 只落一条 ``source_documents`` 记录、**不入队**
 * （``backend/app/modules/ingestion/api.py::create_document``）；只有
 * ``POST /ingestion/documents/{id}/parse``（202）才会 ``enqueue`` 一条 parse task
 * 并在后台推进。所以「上传照片」必须紧跟这一次调用，否则文档永远停在 ``pending``。
 *
 * 请求体是 ``ParseRequest``（``extra="forbid"``）：``parse_generation`` / ``profile``
 * 都可省略，这里传 ``{}``，让后端按 space 级 ``ingestion.parse_profile`` 决定解析档位。
 */
export function submitDocumentParse(documentId: string): Promise<ParseSubmitResult> {
  return api.post<ParseSubmitResult>(
    `/ingestion/documents/${encodeURIComponent(documentId)}/parse`,
    {},
    { timeoutMs: 60_000 },
  );
}

/** 客户端幂等键：同一作答只入账一次（``UNIQUE(space_id,user_id,client_attempt_id)``）。 */
export function newClientAttemptId(): string {
  return createUuid();
}

// ---------------------------------------------------------------- 选题（planning）

/**
 * ``GET /planning/due?limit=`` 的响应类型**尽力而为**：后端 ``DueTaskOut`` 形如
 * ``{task_id, knowledge_point_id, due_at, task_type, status, source}``，没有 ``question_id``
 * 字段（``backend/app/modules/planning/schemas.py`` 的 ``DueTaskOut``）。所以这里按
 * ``unknown[]`` 返回，由 :func:`readDueReview` 逐条守卫后再决定用哪个字段选题。
 */
export function getDueReviews(limit = 20): Promise<unknown[]> {
  return api.get<unknown[]>('/planning/due', { query: { limit } });
}

/** 解析后的一条到期复习。 */
export interface DueReview {
  task_id: string | null;
  /** 后端当前**只**返回知识点；``question_id`` 留作后端补齐后的可选字段。 */
  knowledge_point_id: string | null;
  question_id: string | null;
  due_at: string | null;
  task_type: string;
  status: string;
  source: string;
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null ? (value as Record<string, unknown>) : null;
}

function readString(record: Record<string, unknown>, key: string): string | null {
  const value = record[key];
  return typeof value === 'string' && value !== '' ? value : null;
}

/** 类型守卫：把 ``unknown`` 收敛成 :interface:`DueReview`；结构不对返回 ``null``。 */
export function readDueReview(value: unknown): DueReview | null {
  const record = asRecord(value);
  if (!record) return null;
  const taskType = readString(record, 'task_type');
  if (!taskType) return null;
  return {
    task_id: readString(record, 'task_id'),
    knowledge_point_id: readString(record, 'knowledge_point_id'),
    question_id: readString(record, 'question_id'),
    due_at: readString(record, 'due_at'),
    task_type: taskType,
    status: readString(record, 'status') ?? '',
    source: readString(record, 'source') ?? '',
  };
}

/**
 * ``POST /planning/selection/next`` body ``{task_type, count}``。
 *
 * 注意：后端 ``SelectionOut`` 是**对象** ``{task_type, considered, questions[]}``，
 * 不是数组，所以返回类型是 ``unknown``，用 :func:`readSelectedQuestions` 守卫。
 */
export function getNextSelection(count = 10): Promise<unknown> {
  return api.post<unknown>('/planning/selection/next', { task_type: 'practice', count });
}

/** 一条 AQSE 选题结果（``SelectedQuestionOut``）。 */
export interface SelectedQuestion {
  question_id: string;
  score: number | null;
  reason: string | null;
}

/** 兼容 ``{questions: [...]}`` 与裸数组两种形态，逐条守卫。 */
export function readSelectedQuestions(value: unknown): SelectedQuestion[] {
  const container = asRecord(value);
  const raw = Array.isArray(value) ? value : container?.['questions'];
  if (!Array.isArray(raw)) return [];
  const selected: SelectedQuestion[] = [];
  for (const item of raw) {
    const record = asRecord(item);
    const questionId = record ? readString(record, 'question_id') : null;
    if (!record || !questionId) continue;
    selected.push({
      question_id: questionId,
      score: typeof record['score'] === 'number' ? record['score'] : null,
      reason: readString(record, 'reason'),
    });
  }
  return selected;
}