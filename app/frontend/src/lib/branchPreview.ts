import type {
  BranchDetail,
  BranchPreview,
  BranchTurn,
  Excerpt,
  PreviewTurn,
  RunSnapshot,
  VisibleRunStatus,
} from '@/types/api';

export const QUOTE_PREVIEW_LIMIT = 240;
export const QUESTION_PREVIEW_LIMIT = 160;
export const ANSWER_PREVIEW_LIMIT = 320;

/**
 * 合并连续空白为单个空格、去首尾空白后按 Unicode 码点截断。
 * 仅当发生省略时 truncated=true，省略号由展示层拼接。
 */
export function makeExcerpt(raw: string, maxCodePoints: number): Excerpt {
  const normalized = raw.replace(/\s+/g, ' ').trim();
  const codePoints = Array.from(normalized);
  if (codePoints.length <= maxCodePoints) {
    return { text: normalized, truncated: false };
  }
  return {
    text: codePoints.slice(0, maxCodePoints).join('').trimEnd(),
    truncated: true,
  };
}

export function formatExcerpt(excerpt: Excerpt | null | undefined): string {
  if (!excerpt || !excerpt.text) return '';
  return excerpt.truncated ? `${excerpt.text}…` : excerpt.text;
}

/**
 * 将流式或未完成 Markdown 片段转为紧凑纯文本摘录。
 */
function stripMarkdownToPlainText(markdown: string): string {
  return markdown
    .replace(/```[\s\S]*?```/g, (block) => block.replace(/```[^\n]*\n?|```/g, ' '))
    .replace(/`([^`]+)`/g, '$1')
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/[#>*_~]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

function projectTurn(turn: BranchTurn, activeRun: RunSnapshot | null): PreviewTurn {
  const isTargetOfActiveRun =
    activeRun !== null && activeRun.message_id === turn.question_message_id;

  const activeVersion =
    turn.answer_versions.find((v) => v.id === turn.active_answer_version_id) ??
    turn.answer_versions[turn.answer_versions.length - 1] ??
    null;

  const questionExcerpt = makeExcerpt(turn.question_text, QUESTION_PREVIEW_LIMIT);

  if (isTargetOfActiveRun && activeRun) {
    const plain = stripMarkdownToPlainText(activeRun.text);
    return {
      question_message_id: turn.question_message_id,
      question: questionExcerpt,
      answer: plain ? makeExcerpt(plain, ANSWER_PREVIEW_LIMIT) : null,
      visible_status: activeRun.visible_status,
      run_id: activeRun.run_id,
      seq: activeRun.seq,
    };
  }

  if (activeVersion) {
    const rawSource =
      activeVersion.status === 'completed'
        ? activeVersion.normalized_text || stripMarkdownToPlainText(activeVersion.raw_text)
        : stripMarkdownToPlainText(activeVersion.raw_text || activeVersion.normalized_text);
    const cleaned = rawSource.trim();
    return {
      question_message_id: turn.question_message_id,
      question: questionExcerpt,
      answer: cleaned ? makeExcerpt(cleaned, ANSWER_PREVIEW_LIMIT) : null,
      visible_status: activeVersion.status,
      run_id: activeVersion.run_id ?? '',
      seq: 0,
    };
  }

  // 已提交问题但尚无回答版本
  const fallbackStatus: VisibleRunStatus = 'queued';
  return {
    question_message_id: turn.question_message_id,
    question: questionExcerpt,
    answer: null,
    visible_status: fallbackStatus,
    run_id: '',
    seq: 0,
  };
}

/**
 * 严格遵循 接口设计 V1.0「全景图预览」规则，从 BranchDetail 本地投影 BranchPreview。
 */
export function projectBranchPreview(
  detail: BranchDetail,
  activeRun: RunSnapshot | null,
  revision?: number,
): BranchPreview {
  const effectiveRun = activeRun ?? detail.active_run ?? null;
  const anchor = detail.source?.anchor;
  const sourceText = anchor && anchor.kind !== 'answer' ? anchor.exact_text : null;
  const source_quote =
    sourceText && sourceText.trim() ? makeExcerpt(sourceText, QUOTE_PREVIEW_LIMIT) : null;

  const turns = detail.turns;
  if (turns.length === 0) {
    return {
      branch_id: detail.id,
      tree_id: detail.tree_id,
      revision: revision ?? detail.revision,
      source_quote,
      first_turn: null,
      latest_turn: null,
    };
  }

  const first_turn = projectTurn(turns[0], effectiveRun);
  const latest_turn =
    turns.length === 1 ? first_turn : projectTurn(turns[turns.length - 1], effectiveRun);

  return {
    branch_id: detail.id,
    tree_id: detail.tree_id,
    revision: revision ?? detail.revision,
    source_quote,
    first_turn,
    latest_turn,
  };
}
