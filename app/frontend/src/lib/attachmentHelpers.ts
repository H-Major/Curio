import type { ClientUploadStatus, ParsedAttachmentCitation } from '@/engine/attachmentRules';
import type {
  ApiErrorPayload,
  Attachment,
  AttachmentContextQuery,
  CapabilitiesResponse,
  DraftRecord,
  MaterialRecord,
  ModelCapability,
  UploadRecord,
} from '@/types/api';

/** Older model entries inherit the Harness's search capability. */
export function supportsSearch(
  caps: CapabilitiesResponse | null | undefined,
  model: ModelCapability,
) {
  return caps?.search_available !== false && model.search_available !== false;
}

export function searchHint(
  caps: CapabilitiesResponse | null | undefined,
  model: ModelCapability | undefined,
  enabled: boolean,
) {
  if (!enabled || !model || supportsSearch(caps, model)) return '';
  return model.source === 'custom'
    ? '这个自定义服务不支持联网搜索。'
    : '当前模型的联网搜索不可用。';
}

/** Keep draft files visible when a different model cannot read them. */
export function attachmentAccess(
  caps: CapabilitiesResponse | null | undefined,
  model: ModelCapability | undefined,
  draft: Pick<QuestionDraftSlot, 'uploads' | 'focusAttachmentIds'>,
  inherited: readonly Attachment[],
  searchEnabled: boolean,
) {
  const files = caps?.files;
  const supported = model?.files
    ? new Set([...model.files.readable_extensions, ...model.files.native_image_extensions])
    : null;
  // Draft uploads use the Harness allowlist. Only sending depends on the selected model.
  const uploadExtensions = files?.enabled ? files.extensions : [];
  const readable = uploadExtensions.filter((ext) => !supported || supported.has(ext));
  const enabled = readable.length > 0;
  const required = inherited.filter((file) => !('origin' in file && file.origin === 'generated'));
  const hasFiles = !!(required.length || draft.uploads.length || draft.focusAttachmentIds.some(
    (id) => !inherited.some((file) => file.attachment_id === id && 'origin' in file && file.origin === 'generated'),
  ));
  const available = [...required, ...draft.uploads.map((u) => u.attachment)].filter(
    (file): file is Attachment => file?.availability === 'available',
  );
  const unreadable = available.some((file) => !readable.includes(file.extension));
  let blocked: string | undefined;
  if (hasFiles && (!enabled || unreadable)) {
    blocked = '当前模型不支持读取这些附件，请换个支持该格式的模型，或先移除附件。';
  }
  const hint = searchHint(caps, model, searchEnabled);
  if (
    !blocked &&
    searchEnabled &&
    model?.available &&
    supportsSearch(caps, model) &&
    model.read_search_available === false &&
    available.some((file) => !model.files?.native_image_extensions.includes(file.extension))
  )
    blocked = '当前模型暂不能同时读附件和联网搜索，请先关掉联网搜索或换一个模型。';
  return { uploadExtensions, blocked, hint };
}

export interface ClientUploadItem {
  uploadId: string;
  name: string;
  sizeBytes: number;
  state: ClientUploadStatus;
  /** 0..100，仅 uploading / confirming 时有效 */
  progress: number;
  attachment: Attachment | null;
  error: ApiErrorPayload | null;
  /** 当前浏览器会话内是否仍持有本地 File 句柄（刷新后为 false，失败时改为「重新选择」） */
  hasLocalFile: boolean;
  /** 上传刚就绪后的短暂打勾提示标记 */
  justCompleted: boolean;
}

export type DraftTarget = { harnessId: string; model: string | null; effort: string | null };
export function draftTarget(d: DraftRecord): DraftTarget | undefined {
  if (d.harness_id) return { harnessId: d.harness_id, model: d.model, effort: d.effort };
}

export interface QuestionDraftSlot {
  /** 当前面板的下一问选择，允许空稿预选。 */
  target?: DraftTarget;
  /** 服务端确认的组合，用于对账和清除已保存的目标。 */
  savedTarget?: DraftTarget;
  branchId: string;
  draftId: string | null;
  draftRevision: number;
  question: string;
  focusAttachmentIds: string[];
  uploads: ClientUploadItem[];
  updatedAt: string | null;
  preparingRequestId: string | null;
  isStale: boolean;
  /** 正文或需随草稿同步的目标是否尚未确认写入服务端 */
  hasUnsyncedText: boolean;
  /** 是否存在尚未确认写入服务端的星标变更 */
  hasUnsyncedFocus: boolean;
  syncError: string | null;
  savedQuestion: string;
  savedFocus: string[];
  edit: number;
  dirtySince?: number;
  /** undefined = no conflict, null = the draft has been consumed or removed. */
  conflict?: DraftRecord | null;
}

export interface QuestionHighlightTarget {
  guidanceItemId?: string;
  branchId: string;
  messageId: string;
  versionId?: string | null;
  timestamp: number;
}

export interface ActiveAttachmentPreview {
  branchId: string;
  attachment: Attachment;
  contextQuery: AttachmentContextQuery;
  sourceLabel?: string;
  canFocusInTarget?: boolean;
  targetComposerBranchId?: string | null;
  targetChildKey?: string;
  isHistorical?: boolean;
  anchorRect?: { top: number; left: number; width: number; height: number } | null;
  citation?: ParsedAttachmentCitation | null;
}

export interface ActiveAttachmentViewer {
  showSource?: boolean;
  branchId: string;
  attachment: Attachment;
  contextQuery: AttachmentContextQuery;
  citation?: ParsedAttachmentCitation | null;
  canFocusInTarget?: boolean;
  targetComposerBranchId?: string | null;
  targetChildKey?: string;
  isHistorical?: boolean;
}

export function createEmptyQuestionDraftSlot(branchId: string): QuestionDraftSlot {
  return {
    branchId,
    draftId: null,
    draftRevision: 0,
    question: '',
    focusAttachmentIds: [],
    uploads: [],
    updatedAt: null,
    preparingRequestId: null,
    isStale: false,
    hasUnsyncedText: false,
    hasUnsyncedFocus: false,
    syncError: null,
    savedQuestion: '',
    savedFocus: [],
    edit: 0,
  };
}

export function buildMaterialsCacheKey(branchId: string, query?: AttachmentContextQuery): string {
  if (!query) return `${branchId}|current`;
  if ('run_id' in query) return `${branchId}|run|${query.run_id}`;
  if ('queue_item_id' in query) return `${branchId}|queue|${query.queue_item_id}`;
  if ('version_id' in query && query.version_id) return `${branchId}|version|${query.version_id}`;
  if ('fork_version_id' in query && query.fork_version_id) {
    return `${branchId}|fork|${query.fork_version_id}`;
  }
  if ('draft_id' in query && query.draft_id) return `${branchId}|draft|${query.draft_id}`;
  return `${branchId}|current`;
}

export function mapServerUploadToClient(
  up: UploadRecord,
  existing?: ClientUploadItem,
): ClientUploadItem {
  const mappedState: ClientUploadStatus =
    up.state === 'uploading' && existing?.state === 'confirming' ? 'confirming' : up.state;
  return {
    uploadId: up.upload_id,
    name: up.name,
    sizeBytes: up.size_bytes,
    state: mappedState,
    progress: up.state === 'ready' ? 100 : (existing?.progress ?? 0),
    attachment: up.attachment,
    error: up.error,
    hasLocalFile: existing?.hasLocalFile ?? false,
    justCompleted: existing?.justCompleted ?? false,
  };
}

export function hasQuestionContent(slot: QuestionDraftSlot): boolean {
  return !!(slot.question.trim() || slot.uploads.length || slot.focusAttachmentIds.length);
}

export type DraftMergeMode = 'refresh' | 'acknowledge' | 'replace';

export function mergeServerDraftIntoSlot(
  slot: QuestionDraftSlot,
  serverDraft: DraftRecord,
  mode: DraftMergeMode,
): QuestionDraftSlot {
  // 防止迟到旧版本响应覆盖新状态
  if (slot.draftId === serverDraft.draft_id && serverDraft.draft_revision < slot.draftRevision) {
    return slot;
  }

  const existingById = new Map(slot.uploads.map((u) => [u.uploadId, u]));
  const serverIds = new Set(serverDraft.uploads.map((u) => u.upload_id));

  const mergedUploads: ClientUploadItem[] = serverDraft.uploads.map((up) =>
    mapServerUploadToClient(up, existingById.get(up.upload_id)),
  );

  // 保留尚未预留成功的纯本地排队或本地失败项
  for (const local of slot.uploads) {
    if (
      !serverIds.has(local.uploadId) &&
      (local.state === 'queued_local' || local.state === 'failed')
    ) {
      mergedUploads.push(local);
    }
  }

  const preserveEdits = mode === 'refresh';
  const savedTarget = draftTarget(serverDraft);
  const next: QuestionDraftSlot = {
    ...slot,
    draftId: serverDraft.draft_id,
    draftRevision: serverDraft.draft_revision,
    question: preserveEdits && slot.hasUnsyncedText ? slot.question : serverDraft.question,
    focusAttachmentIds:
      preserveEdits && slot.hasUnsyncedFocus
        ? [...slot.focusAttachmentIds]
        : [...serverDraft.focus_attachment_ids],
    uploads: mergedUploads,
    target: savedTarget,
    savedTarget,
    savedQuestion: serverDraft.question,
    savedFocus: [...serverDraft.focus_attachment_ids],
    updatedAt: serverDraft.updated_at,
    preparingRequestId: serverDraft.preparing_request_id,
    isStale: serverDraft.is_stale,
    hasUnsyncedText: preserveEdits ? slot.hasUnsyncedText : false,
    hasUnsyncedFocus: preserveEdits ? slot.hasUnsyncedFocus : false,
  };

  // 空稿回执不含本地预选。接受冲突版本或载入另一份草稿时仍以服务端为准。
  const keepPreselection =
    mode === 'refresh' &&
    slot.draftId === next.draftId &&
    !savedTarget &&
    !hasQuestionContent(slot) &&
    !hasQuestionContent(next);
  if (mode === 'acknowledge' || next.hasUnsyncedText || next.hasUnsyncedFocus || keepPreselection) {
    next.target = slot.target;
  }
  return next;
}

export function countActiveUploadSlots(uploads: readonly ClientUploadItem[]): number {
  return uploads.filter(
    (u) =>
      u.state === 'queued_local' ||
      u.state === 'reserved' ||
      u.state === 'uploading' ||
      u.state === 'confirming' ||
      u.state === 'ready',
  ).length;
}

export function hasMissingAttachmentInMaterials(
  focusIds: readonly string[],
  uploads: readonly ClientUploadItem[],
  materials: readonly MaterialRecord[],
): boolean {
  const missingSet = new Set<string>();
  for (const m of materials) {
    if (m.availability === 'missing') missingSet.add(m.attachment_id);
  }
  for (const u of uploads) {
    if (u.state === 'ready' && u.attachment?.availability === 'missing') {
      missingSet.add(u.attachment.attachment_id);
    }
  }
  return focusIds.some((id) => missingSet.has(id));
}

export async function readBlobAsText(blob: Blob): Promise<string> {
  if (typeof blob.text === 'function') {
    return blob.text();
  }
  if (typeof FileReader !== 'undefined') {
    return new Promise<string>((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(typeof reader.result === 'string' ? reader.result : '');
      reader.onerror = () => reject(reader.error ?? new Error('读取文本内容失败'));
      reader.readAsText(blob, 'utf-8');
    });
  }
  return '';
}

export async function hasPdfMagicHeader(blob: Blob): Promise<boolean> {
  const head = await readBlobAsText(blob.slice(0, 1024));
  return head.includes('%PDF-');
}
