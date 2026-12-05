/**
 * 导入页的纯函数：把「JSON 粘贴」与「单题表单」转成后端 ``ImportItemIn`` 形状。
 *
 * 后端 ``ImportItemIn`` 继承 ``QuestionCreateIn``（``extra="forbid"``），只有它声明
 * 的字段才合法；这里只做**前端能确定**的校验（空题干、非法 UUID、非法 JSON、
 * 非对象条目），其余交给后端逐条判断，失败原因原样回传给用户。
 */
import type { ImportRawItem } from './api';
import { isUuid } from '../../kernel/utils/uuid';

export interface ParsedImportInput {
  items: ImportRawItem[] | null;
  error: string | null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/**
 * 解析批量 JSON：接受三种写法（与后端 body 的三种形态一一对应）
 * 1. 对象数组 ``[{...}, {...}]``；
 * 2. 信封 ``{"items": [...], "idempotency_key": "..."}``；
 * 3. 单题对象 ``{"stem": "...", ...}``（等价于只有一条）。
 */
export function parseImportJson(text: string): ParsedImportInput {
  const trimmed = text.trim();
  if (!trimmed) {
    return {
      items: null,
      error: '请先粘贴 JSON（单题对象、对象数组或 {items:[...]} 信封）。',
    };
  }

  let parsed: unknown;
  try {
    parsed = JSON.parse(trimmed);
  } catch (error) {
    return {
      items: null,
      error: `JSON 解析失败：${error instanceof Error ? error.message : String(error)}`,
    };
  }

  let candidates: unknown[];
  if (Array.isArray(parsed)) {
    candidates = parsed;
  } else if (isRecord(parsed) && Array.isArray(parsed['items'])) {
    candidates = parsed['items'];
  } else if (isRecord(parsed)) {
    candidates = [parsed];
  } else {
    return { items: null, error: 'JSON 顶层必须是对象或数组。' };
  }

  if (candidates.length === 0) {
    return { items: null, error: 'items 为空：至少需要 1 道题。' };
  }

  const items: ImportRawItem[] = [];
  candidates.forEach((candidate) => {
    if (isRecord(candidate)) {
      items.push(candidate);
    }
  });
  if (items.length !== candidates.length) {
    const badIndex = candidates.findIndex((candidate) => !isRecord(candidate));
    return { items: null, error: `第 ${badIndex + 1} 条不是 JSON 对象。` };
  }

  return { items, error: null };
}

// --------------------------------------------------------------- 单题表单

export interface SingleQuestionFormState {
  stem: string;
  options: string;
  answer: string;
  subject: string;
  stageTag: string;
  questionType: string;
  knowledgePoints: string;
}

export const EMPTY_SINGLE_FORM: SingleQuestionFormState = {
  stem: '',
  options: '',
  answer: '',
  subject: 'math',
  stageTag: '',
  questionType: 'choice',
  knowledgePoints: '',
};

export const QUESTION_TYPE_OPTIONS: ReadonlyArray<{ value: string; label: string }> = [
  { value: 'choice', label: '选择' },
  { value: 'fill', label: '填空' },
  { value: 'simple_calc', label: '简单计算' },
  { value: 'complex_calc', label: '综合计算' },
  { value: 'proof', label: '证明' },
  { value: 'essay', label: '论述' },
];

/** 学段与后端 identity 的 ``STAGE_TAG_RE`` 对齐（2–32 位小写字母/数字/下划线）。 */
const STAGE_TAG_RE = /^[a-z][a-z0-9_]{1,31}$/;

/**
 * 每行一个选项。``A. 文本`` / ``A、文本`` / ``A: 文本`` 会被拆成 ``{key,label}``，
 * 其余行原样作为字符串（后端 ``options`` 是 ``list[Any]``）。
 */
function parseOptions(raw: string): unknown[] | null {
  const lines = raw
    .split('\n')
    .map((line) => line.trim())
    .filter((line) => line.length > 0);
  if (lines.length === 0) return null;

  return lines.map((line) => {
    const match = /^([A-Za-z])[.、,:：)）]\s*(.+)$/.exec(line);
    const key = match?.[1];
    const label = match?.[2];
    if (key && label && label.trim()) {
      return { key: key.toUpperCase(), label: label.trim() };
    }
    return line;
  });
}

/** 答案：``A,B`` → ``{values:["A","B"]}``；单个值 → ``{value:"A"}``；空 → ``{}``。 */
function parseAnswer(raw: string): Record<string, unknown> {
  const trimmed = raw.trim();
  if (!trimmed) return {};
  const parts = trimmed
    .split(/[,，、]/)
    .map((part) => part.trim())
    .filter((part) => part.length > 0);
  if (parts.length <= 1) return { value: trimmed };
  return { values: parts };
}

export interface BuiltImportItem {
  item: ImportRawItem | null;
  error: string | null;
}

/**
 * 单题表单 → 一条 ``ImportItemIn``。
 *
 * ``idempotency_key`` 写进题目本身（后端优先取条目级键），这样同一表单重复提交
 * 会稳定命中幂等，不会因为信封索引 ``:0`` 的拼装方式产生歧义。
 */
export function buildSingleImportItem(
  form: SingleQuestionFormState,
  idempotencyKey: string | null,
): BuiltImportItem {
  const stem = form.stem.trim();
  if (!stem) return { item: null, error: '题干不能为空。' };

  if (!form.questionType) return { item: null, error: '请选择题型。' };

  const subject = form.subject.trim();
  if (!subject) return { item: null, error: '学科不能为空（例如 math）。' };

  const stageTag = form.stageTag.trim();
  if (stageTag && !STAGE_TAG_RE.test(stageTag)) {
    return {
      item: null,
      error: '学段必须匹配小写字母/数字/下划线（例如 middle，2–32 字符）。',
    };
  }

  const knowledgePointIds: string[] = [];
  const rawKnowledgePoints = form.knowledgePoints.trim();
  if (rawKnowledgePoints) {
    for (const part of rawKnowledgePoints.split(/[,，\s]+/).filter((value) => value.length > 0)) {
      if (!isUuid(part)) {
        return { item: null, error: `知识点 id 不是合法 UUID：${part}` };
      }
      knowledgePointIds.push(part.trim());
    }
  }

  const item: ImportRawItem = {
    scope: 'personal',
    subject,
    question_type: form.questionType,
    stem,
    answer: parseAnswer(form.answer),
  };

  const options = parseOptions(form.options);
  if (options) item['options'] = options;
  if (stageTag) item['stage_tag'] = stageTag;
  if (knowledgePointIds.length > 0) item['knowledge_point_ids'] = knowledgePointIds;
  if (idempotencyKey) item['idempotency_key'] = idempotencyKey;

  return { item, error: null };
}