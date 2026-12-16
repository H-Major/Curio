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
  HARNESS_UNAVAILABLE: '所选 Harness 不可用，请刷新后重新选择。',
  MODEL_VISIBILITY_CONFLICT: '请先更换默认或辅助模型，或重新勾选要使用的模型。',
  MODEL_UNAVAILABLE: '当前配置的模型不可用或被 Harness 拒绝，请重新选择、重试连接或确认改用默认组合。',
  LOGOUT_FAILED: '退出 Codex 失败，请重新检测后重试。',
  CODEX_UNREACHABLE: '无法连接 Codex，请检查连接与认证状态后手动重试。',
  SEARCH_UNAVAILABLE: '联网搜索不可用，本轮已结束，请稍后手动重试。',
  SUMMARY_FAILED: '父分支历史摘要整理失败，已保留选文与草稿，可重试创建。',
  PERMISSION_DENIED: '当前学习模式禁止执行该未授权操作。',
  NOT_FOUND: '目标资源不存在或已被删除。',
  DRAFT_CONFLICT: '草稿已在其他位置更新，已为您重新同步最新状态，保留未同步文本。',
  DRAFT_LOCKED: '当前草稿正在准备提交中，请稍候。',
  UPLOAD_CONFLICT: '该上传项状态已变化，已重新核对最新上传状态。',
  ATTACHMENT_NOT_READY: '仍有附件正在上传、确认或上传失败，请等待就绪或处理失败项后再发送。',
  ATTACHMENT_MISSING: '该资料原件已缺失，无法打开或作为本轮重点。',
  FILE_TOO_LARGE: '单份文件超过 100 MiB 上限，未上传该文件。',
  UNSUPPORTED_FILE_TYPE: '当前不支持上传该文件格式。',
  PREVIEW_UNAVAILABLE: '该文件格式不支持站内直接预览，可点击「向 Harness 提问」将其设为本轮重点。',
  TOO_MANY_FILES: '单轮最多新增 10 份资料，已超出部分未加入。',
  EMPTY_FILE: '不支持上传空文件（0 字节）。',
  INVALID_FILE: '文件内容损坏或与后缀格式不符，无法上传。',
  ENCRYPTED_FILE: '检测到文件已加密或受密码保护，请解密后再上传。',
  SIZE_MISMATCH: '上传文件大小与声明不一致，请重新上传。',
  INVALID_ATTACHMENT_INPUT: '附件参数或重点选择无效，请刷新草稿后重试。',
  INVALID_BACKUP: '备份校验失败或附件包不完整，未执行恢复。',
  FILE_READER_UNAVAILABLE: '文档读取依赖暂不可用，请检查运行环境后重试。',
  STORAGE_FULL: '本地磁盘空间不足，无法保存附件。',
  UPLOAD_INTERRUPTED: '上传已中断，请重新选择文件或移除。',
  NETWORK_ERROR: '无法连接到本地 CurioTree 服务，请确认服务已运行。',
  UNKNOWN_ERROR: '请求执行失败，请稍后重试。',
};

export function formatErrorDisplay(payload: ApiErrorPayload | null | undefined): string {
  if (!payload) return '';
  return payload.message || DEFAULT_ERROR_MESSAGES[payload.code] || DEFAULT_ERROR_MESSAGES.UNKNOWN_ERROR;
}
