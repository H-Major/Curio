import type { ApiErrorCode, ApiErrorPayload } from '@/types/api';

export const DEFAULT_ERROR_MESSAGES: Record<ApiErrorCode, string> = {
  HISTORICAL_VERSION_READ_ONLY: '当前查看的是历史只读版本，请返回当前路径后再决定是否提交。',
  BRANCH_BUSY: '当前分支仍有正在执行的任务，请等待完成或先取消当前任务。',
  HAS_DESCENDANT_ANCHOR: '该轮或后续问答已有子分支，请继续提问。',
  REVISION_CONFLICT: '树结构已发生变化，已为您刷新最新状态，请确认后再重试操作。',
  KEY_CONFLICT: '请求幂等键冲突，请刷新后重新提交。',
  INVALID_ANCHOR: '所选原文区间无法在目标回答中唯一匹配，请重新划词。',
  INPUT_TOO_LONG: '当前问题与引用内容超出模型窗口上限，请缩短输入后再试。',
  UNSUPPORTED_EFFORT: '当前所选模型不支持该思考强度，请重新选择有效档位。',
  MODEL_UNAVAILABLE: '当前配置的模型不可用或被 Harness 拒绝，请重新选择、重试连接或确认改用默认组合。',
  CODEX_UNREACHABLE: '无法连接 Codex，请检查连接与认证状态后手动重试。',
  SEARCH_UNAVAILABLE: '联网搜索不可用，本轮已结束，请稍后手动重试。',
  SUMMARY_FAILED: '父分支历史摘要整理失败，已保留选文与草稿，可重试创建。',
  PERMISSION_DENIED: '当前学习模式禁止执行该未授权操作。',
  NOT_FOUND: '目标资源不存在或已被删除。',
  NETWORK_ERROR: '无法连接到本地 CurioTree 服务，请确认服务已运行。',
  UNKNOWN_ERROR: '请求执行失败，请稍后重试。',
};

export function formatErrorDisplay(payload: ApiErrorPayload | null | undefined): string {
  if (!payload) return '';
  return payload.message || DEFAULT_ERROR_MESSAGES[payload.code] || DEFAULT_ERROR_MESSAGES.UNKNOWN_ERROR;
}
