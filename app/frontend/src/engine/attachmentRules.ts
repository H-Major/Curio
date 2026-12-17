/**
 * 纯 TypeScript 附件规则、校验与引用解析引擎
 * 约束：零 Vue / Pinia / API / Store 依赖，可直接单测。
 */

import type {
  AnchorInput,
  AttachmentPreviewKind,
  FilesCapability,
} from '@/types/api';

export const DEFAULT_MAX_NEW_FILES = 10;
export const DEFAULT_MAX_FILE_BYTES = 104_857_600; // 100 MiB

export type AttachmentCategory =
  | 'image'
  | 'pdf'
  | 'doc'
  | 'sheet'
  | 'slide'
  | 'code'
  | 'data'
  | 'text'
  | 'other';

const IMAGE_EXTS = new Set(['png', 'jpg', 'jpeg', 'webp']);
const PDF_EXTS = new Set(['pdf']);
const DOC_EXTS = new Set(['docx', 'doc']);
const SHEET_EXTS = new Set(['xlsx', 'xls', 'csv', 'tsv']);
const SLIDE_EXTS = new Set(['pptx', 'ppt']);
const DATA_EXTS = new Set(['json', 'xml', 'yaml', 'yml']);
const TEXT_EXTS = new Set(['txt', 'md']);
const COMMON_CODE_EXTS = new Set([
  'py',
  'ts',
  'tsx',
  'js',
  'jsx',
  'c',
  'cpp',
  'h',
  'hpp',
  'rs',
  'go',
  'java',
  'kt',
  'rb',
  'sh',
  'sql',
  'css',
  'html',
  'vue',
]);

const SAFE_NATIVE_IMAGE_MIMES = new Set(['image/png', 'image/jpeg', 'image/webp']);
const ALLOWED_CITATION_KEYS = new Set(['page', 'sheet', 'line_start', 'line_end', 'chapter']);
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * 按最后一个后缀识别文件扩展名（忽略大小写，不带点）。
 * 拒绝仅前导点（如 `.gitignore`）或末尾点。
 */
export function extractFileExtension(filename: string): string {
  const base = filename.trim().split(/[\\/]/).pop() ?? '';
  const dotIdx = base.lastIndexOf('.');
  if (dotIdx <= 0 || dotIdx === base.length - 1) return '';
  return base.slice(dotIdx + 1).toLowerCase();
}

export function classifyAttachmentCategory(
  extension: string,
  sourceExtensions: readonly string[] = [],
): AttachmentCategory {
  const ext = extension.toLowerCase().replace(/^\./, '');
  if (!ext) return 'other';
  if (IMAGE_EXTS.has(ext)) return 'image';
  if (PDF_EXTS.has(ext)) return 'pdf';
  if (DOC_EXTS.has(ext)) return 'doc';
  if (SHEET_EXTS.has(ext)) return 'sheet';
  if (SLIDE_EXTS.has(ext)) return 'slide';
  if (sourceExtensions.some((s) => s.toLowerCase() === ext) || COMMON_CODE_EXTS.has(ext)) {
    return 'code';
  }
  if (DATA_EXTS.has(ext)) return 'data';
  if (TEXT_EXTS.has(ext)) return 'text';
  return 'other';
}

export function formatFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return '0 B';
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  const kib = bytes / 1024;
  if (kib < 1024) return `${kib.toFixed(kib >= 100 ? 0 : 1)} KiB`;
  const mib = kib / 1024;
  return `${mib.toFixed(mib >= 100 ? 0 : 1)} MiB`;
}

/**
 * 中间截断文件名并始终完整保留后缀。
 */
export function truncateFilenameMiddle(filename: string, maxChars = 28): string {
  const chars = Array.from(filename);
  if (chars.length <= maxChars || maxChars < 8) return filename;

  const dotIdx = filename.lastIndexOf('.');
  const hasExt = dotIdx > 0 && dotIdx < filename.length - 1;
  const extPart = hasExt ? Array.from(filename.slice(dotIdx)) : [];
  const stemPart = hasExt ? Array.from(filename.slice(0, dotIdx)) : chars;

  // 若后缀过长导致无法保留前后，直接尾部保后缀
  const reserveRight = extPart.length + 3; // 至少保留后缀前 3 个字符
  if (reserveRight + 4 >= maxChars) {
    const keepRight = Math.min(chars.length - 2, Math.max(extPart.length, maxChars - 4));
    const keepLeft = Math.max(2, maxChars - keepRight - 1);
    return `${chars.slice(0, keepLeft).join('')}…${chars.slice(chars.length - keepRight).join('')}`;
  }

  const availStem = maxChars - extPart.length - 1; // 1 为省略号
  const leftCount = Math.max(2, Math.ceil(availStem * 0.65));
  const rightStemCount = Math.max(1, availStem - leftCount);

  return `${stemPart.slice(0, leftCount).join('')}…${stemPart.slice(stemPart.length - rightStemCount).join('')}${extPart.join('')}`;
}

export function generateClipboardImageName(mimeType: string, now = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  const stamp = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
  const lower = (mimeType || '').toLowerCase();
  let ext = 'png';
  if (lower.includes('jpeg') || lower.includes('jpg')) ext = 'jpg';
  else if (lower.includes('webp')) ext = 'webp';
  return `screenshot-${stamp}.${ext}`;
}

export function buildChildDraftScopeKey(branchId: string, anchor: AnchorInput): string {
  if (anchor.kind === 'answer') return `${branchId}:${anchor.message_version_id}:answer`;
  return `${branchId}:${anchor.message_version_id}:${anchor.normalization_version}:${anchor.start_offset}:${anchor.end_offset}`;
}

export interface CandidateFileLike {
  name: string;
  size: number;
  type?: string;
}

export interface RejectedCandidateFile {
  name: string;
  size: number;
  code: 'EMPTY_FILE' | 'FILE_TOO_LARGE' | 'UNSUPPORTED_FILE_TYPE' | 'TOO_MANY_FILES' | 'INVALID_FILE';
  message: string;
}

export interface FileValidationBatchResult<T extends CandidateFileLike> {
  accepted: T[];
  rejected: RejectedCandidateFile[];
}

/**
 * 批量前置校验候选文件：
 * - 单份 1..max_file_bytes（默认 100 MiB），不设合计大小上限
 * - 单轮新增（排队 + 预留 + 上传 + 就绪）最多 max_new_files（默认 10）份
 * - 按服务端下发的 extensions 校验末后缀（忽略大小写）
 * - 超限项仅拦截对应文件，其余合法文件正常保留
 */
function hasControlChars(value: string): boolean {
  for (let i = 0; i < value.length; i += 1) {
    if (value.charCodeAt(i) < 32) return true;
  }
  return false;
}

export function validateCandidateFiles<T extends CandidateFileLike>(
  candidates: readonly T[],
  currentActiveSlotCount: number,
  filesCap: FilesCapability | null | undefined,
): FileValidationBatchResult<T> {
  const maxNewFiles = filesCap?.max_new_files ?? DEFAULT_MAX_NEW_FILES;
  const maxFileBytes = filesCap?.max_file_bytes ?? DEFAULT_MAX_FILE_BYTES;
  const allowedExts = new Set((filesCap?.extensions ?? []).map((e) => e.toLowerCase()));

  const accepted: T[] = [];
  const rejected: RejectedCandidateFile[] = [];
  let usedSlots = Math.max(0, currentActiveSlotCount);

  for (const file of candidates) {
    const cleanName = (file.name || '').trim();
    if (!cleanName || hasControlChars(cleanName)) {
      rejected.push({
        name: file.name || '未命名文件',
        size: file.size,
        code: 'INVALID_FILE',
        message: `「${file.name || '未命名文件'}」文件名无效，已忽略。`,
      });
      continue;
    }

    if (file.size <= 0) {
      rejected.push({
        name: cleanName,
        size: file.size,
        code: 'EMPTY_FILE',
        message: `「${cleanName}」为空文件（0 字节），不支持上传。`,
      });
      continue;
    }

    if (file.size > maxFileBytes) {
      rejected.push({
        name: cleanName,
        size: file.size,
        code: 'FILE_TOO_LARGE',
        message: `「${cleanName}」超过单份 ${Math.round(maxFileBytes / (1024 * 1024))} MiB 上限，已跳过。`,
      });
      continue;
    }

    const ext = extractFileExtension(cleanName);
    if (!ext || (allowedExts.size > 0 && !allowedExts.has(ext))) {
      rejected.push({
        name: cleanName,
        size: file.size,
        code: 'UNSUPPORTED_FILE_TYPE',
        message: `「${cleanName}」格式（${ext ? `.${ext}` : '无后缀'}）当前不支持上传。`,
      });
      continue;
    }

    if (usedSlots >= maxNewFiles) {
      rejected.push({
        name: cleanName,
        size: file.size,
        code: 'TOO_MANY_FILES',
        message: `单轮最多新增 ${maxNewFiles} 份资料，「${cleanName}」已超出上限。`,
      });
      continue;
    }

    usedSlots += 1;
    accepted.push(file);
  }

  return { accepted, rejected };
}

export type ClientUploadStatus =
  | 'queued_local'
  | 'reserved'
  | 'uploading'
  | 'confirming'
  | 'ready'
  | 'failed';

export interface UploadGateItem {
  state: ClientUploadStatus;
  availability?: 'available' | 'missing';
}

export interface SendGateInput {
  question: string;
  uploads: readonly UploadGateItem[];
  hasMissingFocus?: boolean;
  isStale?: boolean;
  isPreparing?: boolean;
  isHistorical?: boolean;
  isBranchBusy?: boolean;
  filesBlockedMessage?: string;
  isModelBlocked?: boolean;
  isSubmitting?: boolean;
}

export interface SendGateResult {
  allowed: boolean;
  reasonCode:
    | null
    | 'SUBMITTING'
    | 'PREPARING'
    | 'BRANCH_BUSY'
    | 'HISTORICAL'
    | 'STALE_DRAFT'
    | 'EMPTY_QUESTION'
    | 'UPLOADS_PENDING'
    | 'UPLOADS_FAILED'
    | 'MISSING_ATTACHMENT'
    | 'FILES_UNSUPPORTED'
    | 'MODEL_BLOCKED';
  message: string | null;
}

export function evaluateSendGate(input: SendGateInput): SendGateResult {
  if (input.isSubmitting) {
    return { allowed: false, reasonCode: 'SUBMITTING', message: '正在提交，请稍候。' };
  }
  if (input.isPreparing) {
    return { allowed: false, reasonCode: 'PREPARING', message: '正在准备分支，请稍候。' };
  }
  if (input.isHistorical) {
    return { allowed: false, reasonCode: 'HISTORICAL', message: '历史版本仅可查看，返回当前路径后可提问。' };
  }
  if (input.isStale) {
    return { allowed: false, reasonCode: 'STALE_DRAFT', message: '来源回答已离开当前路径，该草稿仅供回看或丢弃。' };
  }
  if (input.isBranchBusy) {
    return { allowed: false, reasonCode: 'BRANCH_BUSY', message: '当前分支仍有正在执行的任务。' };
  }
  if (input.filesBlockedMessage) {
    return { allowed: false, reasonCode: 'FILES_UNSUPPORTED', message: input.filesBlockedMessage };
  }
  if (input.isModelBlocked) {
    return { allowed: false, reasonCode: 'MODEL_BLOCKED', message: '请先确认或修正当前模型与思考强度组合。' };
  }

  const hasPendingUpload = input.uploads.some(
    (u) =>
      u.state === 'queued_local' ||
      u.state === 'reserved' ||
      u.state === 'uploading' ||
      u.state === 'confirming',
  );
  if (hasPendingUpload) {
    return {
      allowed: false,
      reasonCode: 'UPLOADS_PENDING',
      message: '请等待全部新增附件上传并确认就绪后再发送。',
    };
  }

  const hasFailedUpload = input.uploads.some((u) => u.state === 'failed');
  if (hasFailedUpload) {
    return {
      allowed: false,
      reasonCode: 'UPLOADS_FAILED',
      message: '存在上传失败的附件，请先重试或移除后再发送。',
    };
  }

  const hasMissingReady = input.uploads.some(
    (u) => u.state === 'ready' && u.availability === 'missing',
  );
  if (hasMissingReady || input.hasMissingFocus) {
    return {
      allowed: false,
      reasonCode: 'MISSING_ATTACHMENT',
      message: '包含原件缺失的附件或重点，请移除后再发送。',
    };
  }

  if (!input.question.trim()) {
    return {
      allowed: false,
      reasonCode: 'EMPTY_QUESTION',
      message: input.uploads.length > 0 ? '请输入问题后再发送' : '请输入问题',
    };
  }

  return { allowed: true, reasonCode: null, message: null };
}

export interface ParsedAttachmentCitation {
  attachmentId: string;
  page?: number;
  sheet?: string;
  lineStart?: number;
  lineEnd?: number;
  chapter?: string;
}

/**
 * 严格按接口设计 §6.6 解析 Markdown 回答引用：
 * `#ct-file/{attachment_id}`，可选查询参数仅限 page、sheet、line_start、line_end、chapter。
 * 禁止重复键、未知键、非法 UUID、非正整数及任意 URL。
 */
export function parseAttachmentCitationHref(rawHref: string): ParsedAttachmentCitation | null {
  const href = rawHref.trim();
  if (!href.startsWith('#ct-file/')) return null;

  const rest = href.slice('#ct-file/'.length);
  const qIdx = rest.indexOf('?');
  const idPart = qIdx >= 0 ? rest.slice(0, qIdx) : rest;
  const queryPart = qIdx >= 0 ? rest.slice(qIdx + 1) : '';

  if (!UUID_RE.test(idPart)) return null;

  const result: ParsedAttachmentCitation = {
    attachmentId: idPart.toLowerCase(),
  };

  if (qIdx >= 0) {
    if (!queryPart) return null;
    const seenKeys = new Set<string>();
    const pairs = queryPart.split('&');
    for (const pair of pairs) {
      if (!pair) return null;
      const eqIdx = pair.indexOf('=');
      if (eqIdx <= 0) return null;
      const key = pair.slice(0, eqIdx);
      const encodedVal = pair.slice(eqIdx + 1);
      if (!ALLOWED_CITATION_KEYS.has(key) || seenKeys.has(key)) {
        return null;
      }
      seenKeys.add(key);

      let value: string;
      try {
        value = decodeURIComponent(encodedVal.replace(/\+/g, '%20'));
      } catch {
        return null;
      }
      if (!value) return null;

      if (key === 'page' || key === 'line_start' || key === 'line_end') {
        if (!/^[1-9]\d*$/.test(value)) return null;
        const num = Number(value);
        if (!Number.isSafeInteger(num) || num < 1) return null;
        if (key === 'page') result.page = num;
        else if (key === 'line_start') result.lineStart = num;
        else result.lineEnd = num;
      } else if (key === 'sheet') {
        result.sheet = value;
      } else if (key === 'chapter') {
        result.chapter = value;
      }
    }

    if (result.lineEnd !== undefined && result.lineStart === undefined) {
      return null;
    }
    if (
      result.lineStart !== undefined &&
      result.lineEnd !== undefined &&
      result.lineEnd < result.lineStart
    ) {
      return null;
    }
  }

  return result;
}

/**
 * 浏览器侧二次核验是否可安全原生预览（preview_kind 为服务端上限，浏览器仍须核验）。
 */
export function resolveEffectivePreviewKind(
  previewKind: AttachmentPreviewKind,
  mediaType: string,
  options: { pdfSupported?: boolean } = {},
): AttachmentPreviewKind {
  const mime = (mediaType || '').split(';')[0].trim().toLowerCase();
  if (previewKind === 'image') {
    return SAFE_NATIVE_IMAGE_MIMES.has(mime) ? 'image' : 'none';
  }
  if (previewKind === 'text') {
    return 'text';
  }
  if (previewKind === 'pdf') {
    if (options.pdfSupported === false) return 'none';
    return mime === 'application/pdf' ? 'pdf' : 'none';
  }
  return 'none';
}

export function buildAcceptAttribute(extensions: readonly string[]): string {
  return extensions
    .map((e) => e.trim().toLowerCase().replace(/^\./, ''))
    .filter(Boolean)
    .map((e) => `.${e}`)
    .join(',');
}
