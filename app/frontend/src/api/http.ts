import { createIdempotencyKey } from './idempotency';
import axios, { type AxiosInstance, type AxiosResponse } from 'axios';
import { projectBranchPreview } from '@/lib/branchPreview';
import { ApiError, normalizeApiError, normalizeErrorCode } from './errors';
import type {
  ApiErrorPayload,
  ApprovalReplyRequest,
  ApprovalReplyResponse,
  AsyncRequestStatus,
  AttachmentContextQuery,
  BackupRecord,
  BranchAttachmentsResponse,
  BranchDetail,
  BranchPreview,
  CancelRunRequest,
  CapabilitiesResponse,
  CreateChildBranchAccepted,
  CreateChildBranchRequest,
  CreateDraftRequest,
  CreateTreeRequest,
  CreateTreeResponse,
  DraftRecord,
  GlobalSettings,
  PatchDraftRequest,
  PatchGlobalSettingsRequest,
  RegenerateAccepted,
  RegenerateMessageRequest,
  RenameBranchResponse,
  RenameRequest,
  RenameTreeResponse,
  ReserveUploadRequest,
  RestoreBackupRequest,
  RestoreBackupResponse,
  RetryRunAccepted,
  RunSnapshot,
  SubmitQuestionAccepted,
  SubmitQuestionRequest,
  TreeDetail,
  TreeExportPayload,
  TreeSummary,
  UploadRecord,
  UsageSnapshot,
  VersionLookupResponse,
} from '@/types/api';

export interface UploadMutationResult {
  upload: UploadRecord;
  draftRevision: number | null;
}

export interface UploadDeleteResult {
  draftRevision: number | null;
}

export interface UploadContentOptions {
  signal?: AbortSignal;
  onProgress?: (loaded: number, total: number) => void;
}

export interface AttachmentContentResult {
  blob: Blob;
  contentType: string;
}

export interface LoginStatus {
  state: 'idle' | 'pending' | 'complete' | 'expired' | 'failed';
  url: string | null;
  code?: string | null;
}

export interface CurioApiClient {
  codexLogin(action: 'start' | 'status' | 'cancel'): Promise<LoginStatus>;
  reuseHostLogin(): Promise<CapabilitiesResponse>;
  listTrees(): Promise<TreeSummary[]>;
  createTree(req: CreateTreeRequest): Promise<CreateTreeResponse>;
  getTree(treeId: string): Promise<TreeDetail>;
  renameTree(treeId: string, req: RenameRequest): Promise<RenameTreeResponse>;
  deleteTree(treeId: string, revision: number): Promise<void>;

  renameBranch(branchId: string, req: RenameRequest): Promise<RenameBranchResponse>;
  deleteBranch(branchId: string, revision: number): Promise<void>;
  savePreference(
    id: string,
    req: import('@/types/api').NodePreference,
  ): Promise<import('@/types/api').NodePreference>;
  cancelPreparation(id: string): Promise<AsyncRequestStatus>;
  getBranch(branchId: string): Promise<BranchDetail>;
  getBranchPreview(branchId: string): Promise<BranchPreview>;
  getVersion(versionId: string): Promise<VersionLookupResponse>;

  createChildBranch(
    branchId: string,
    req: CreateChildBranchRequest,
    idempotencyKey: string,
  ): Promise<CreateChildBranchAccepted>;
  getRequest(requestId: string): Promise<AsyncRequestStatus>;

  submitQuestion(
    branchId: string,
    req: SubmitQuestionRequest,
    idempotencyKey: string,
  ): Promise<SubmitQuestionAccepted>;
  regenerateMessage(
    messageId: string,
    req: RegenerateMessageRequest,
    idempotencyKey: string,
  ): Promise<RegenerateAccepted>;
  retryRun(runId: string, idempotencyKey: string): Promise<RetryRunAccepted>;
  cancelRun(runId: string, req: CancelRunRequest): Promise<RunSnapshot>;
  getRun(runId: string): Promise<RunSnapshot>;
  replyApproval(approvalId: string, req: ApprovalReplyRequest): Promise<ApprovalReplyResponse>;

  getSettings(): Promise<GlobalSettings>;
  patchSettings(req: PatchGlobalSettingsRequest): Promise<GlobalSettings>;
  getCapabilities(): Promise<CapabilitiesResponse>;
  logoutCodex(): Promise<CapabilitiesResponse>;
  checkConnection(): Promise<CapabilitiesResponse>;
  getBranchUsage(branchId: string): Promise<UsageSnapshot>;
  exportTree(treeId: string): Promise<TreeExportPayload>;

  listBackups(): Promise<BackupRecord[]>;
  createBackup(): Promise<BackupRecord>;
  restoreBackup(backupId: string, req: RestoreBackupRequest): Promise<RestoreBackupResponse>;

  // 文件处理：草稿、三阶段分文件上传、授权清单与受控原件（接口设计 §6）
  listBranchDrafts(branchId: string): Promise<DraftRecord[]>;
  createBranchDraft(branchId: string, req: CreateDraftRequest): Promise<DraftRecord>;
  getDraft(draftId: string): Promise<DraftRecord>;
  patchDraft(draftId: string, req: PatchDraftRequest, draftRevision: number): Promise<DraftRecord>;
  deleteDraft(draftId: string, draftRevision: number): Promise<void>;

  reserveDraftUpload(
    draftId: string,
    uploadId: string,
    req: ReserveUploadRequest,
  ): Promise<UploadMutationResult>;
  uploadDraftContent(
    draftId: string,
    uploadId: string,
    file: Blob,
    options?: UploadContentOptions,
  ): Promise<UploadMutationResult>;
  deleteDraftUpload(draftId: string, uploadId: string): Promise<UploadDeleteResult>;

  getBranchAttachments(
    branchId: string,
    query?: AttachmentContextQuery,
  ): Promise<BranchAttachmentsResponse>;
  getAttachmentContent(
    branchId: string,
    attachmentId: string,
    query?: AttachmentContextQuery,
    signal?: AbortSignal,
  ): Promise<AttachmentContentResult>;
}

function parseDraftRevisionHeader(
  headers: Record<string, unknown> | undefined | null,
): number | null {
  if (!headers) return null;
  const raw =
    headers['x-draft-revision'] ?? headers['X-Draft-Revision'] ?? headers['X-DRAFT-REVISION'];
  if (raw === undefined || raw === null) return null;
  const parsed = Number(raw);
  return Number.isInteger(parsed) && parsed > 0 ? parsed : null;
}

function buildAttachmentQueryParams(query?: AttachmentContextQuery): Record<string, string> {
  if (!query) return {};
  if ('version_id' in query && query.version_id) {
    return { version_id: query.version_id };
  }
  if ('fork_version_id' in query && query.fork_version_id) {
    return { fork_version_id: query.fork_version_id };
  }
  if ('draft_id' in query && query.draft_id) {
    return { draft_id: query.draft_id };
  }
  return {};
}

function resolveApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL?.trim();
  if (configured) {
    return configured.replace(/\/+$/, '');
  }
  return '/api/v1';
}

export class RealHttpClient implements CurioApiClient {
  private readonly http: AxiosInstance;
  private readonly baseURL: string;

  constructor(baseURL = resolveApiBaseUrl()) {
    this.baseURL = baseURL;
    this.http = axios.create({
      baseURL,
      timeout: 30_000,
      headers: {
        'Content-Type': 'application/json',
      },
      withCredentials: true,
    });
  }

  private async requestWithResponse<T>(fn: () => Promise<AxiosResponse<T>>): Promise<AxiosResponse<T>> {
    try {
      return await fn();
    } catch (err) {
      throw normalizeApiError(err);
    }
  }

  private async request<T>(fn: () => Promise<{ data: T }>): Promise<T> {
    try {
      const res = await fn();
      return res.data;
    } catch (err) {
      throw normalizeApiError(err);
    }
  }

  async listTrees(): Promise<TreeSummary[]> {
    const data = await this.request<TreeSummary[] | { trees: TreeSummary[] }>(() =>
      this.http.get('/trees'),
    );
    return Array.isArray(data) ? data : (data.trees ?? []);
  }

  createTree(req: CreateTreeRequest): Promise<CreateTreeResponse> {
    return this.request(() =>
      this.http.post('/trees', req, {
        headers: { 'Idempotency-Key': createIdempotencyKey('tree') },
      }),
    );
  }

  getTree(treeId: string): Promise<TreeDetail> {
    return this.request(() => this.http.get(`/trees/${encodeURIComponent(treeId)}`));
  }

  renameTree(treeId: string, req: RenameRequest): Promise<RenameTreeResponse> {
    return this.request(() => this.http.patch(`/trees/${encodeURIComponent(treeId)}`, req));
  }

  async deleteTree(treeId: string, revision: number): Promise<void> {
    await this.request(() =>
      this.http.delete(`/trees/${encodeURIComponent(treeId)}`, {
        headers: { 'If-Match': String(revision) },
      }),
    );
  }

  renameBranch(branchId: string, req: RenameRequest): Promise<RenameBranchResponse> {
    return this.request(() => this.http.patch(`/branches/${encodeURIComponent(branchId)}`, req));
  }

  async deleteBranch(branchId: string, revision: number): Promise<void> {
    await this.request(() =>
      this.http.delete(`/branches/${encodeURIComponent(branchId)}`, {
        headers: { 'If-Match': String(revision) },
      }),
    );
  }

  savePreference(
    id: string,
    req: import('@/types/api').NodePreference,
  ): Promise<import('@/types/api').NodePreference> {
    return this.request(() =>
      this.http.patch('/branches/' + encodeURIComponent(id) + '/preferences', req),
    );
  }
  cancelPreparation(id: string): Promise<AsyncRequestStatus> {
    return this.request(() =>
      this.http.post('/requests/' + encodeURIComponent(id) + '/cancel', {}),
    );
  }
  getBranch(branchId: string): Promise<BranchDetail> {
    return this.request(() => this.http.get(`/branches/${encodeURIComponent(branchId)}`));
  }

  async getBranchPreview(branchId: string): Promise<BranchPreview> {
    try {
      return await this.request<BranchPreview>(() =>
        this.http.get(`/branches/${encodeURIComponent(branchId)}/preview`),
      );
    } catch (err) {
      // 后端尚未实现 /preview 端点时平滑回退到 getBranch 并本地按契约投影
      if (err instanceof ApiError && (err.status === 404 || err.status === 405)) {
        const detail = await this.getBranch(branchId);
        return projectBranchPreview(detail, detail.active_run);
      }
      throw err;
    }
  }

  getVersion(versionId: string): Promise<VersionLookupResponse> {
    return this.request(() => this.http.get(`/versions/${encodeURIComponent(versionId)}`));
  }

  createChildBranch(
    branchId: string,
    req: CreateChildBranchRequest,
    idempotencyKey: string,
  ): Promise<CreateChildBranchAccepted> {
    return this.request(() =>
      this.http.post(`/branches/${encodeURIComponent(branchId)}/children`, req, {
        headers: { 'Idempotency-Key': idempotencyKey },
      }),
    );
  }

  getRequest(requestId: string): Promise<AsyncRequestStatus> {
    return this.request(() => this.http.get(`/requests/${encodeURIComponent(requestId)}`));
  }

  submitQuestion(
    branchId: string,
    req: SubmitQuestionRequest,
    idempotencyKey: string,
  ): Promise<SubmitQuestionAccepted> {
    return this.request(() =>
      this.http.post(`/branches/${encodeURIComponent(branchId)}/questions`, req, {
        headers: { 'Idempotency-Key': idempotencyKey },
      }),
    );
  }

  regenerateMessage(
    messageId: string,
    req: RegenerateMessageRequest,
    idempotencyKey: string,
  ): Promise<RegenerateAccepted> {
    return this.request(() =>
      this.http.post(`/messages/${encodeURIComponent(messageId)}/regenerate`, req, {
        headers: { 'Idempotency-Key': idempotencyKey },
      }),
    );
  }

  retryRun(runId: string, idempotencyKey: string): Promise<RetryRunAccepted> {
    return this.request(() =>
      this.http.post(
        `/runs/${encodeURIComponent(runId)}/retry`,
        {},
        {
          headers: { 'Idempotency-Key': idempotencyKey },
        },
      ),
    );
  }

  cancelRun(runId: string, req: CancelRunRequest): Promise<RunSnapshot> {
    return this.request(() => this.http.post(`/runs/${encodeURIComponent(runId)}/cancel`, req));
  }

  getRun(runId: string): Promise<RunSnapshot> {
    return this.request(() => this.http.get(`/runs/${encodeURIComponent(runId)}`));
  }

  replyApproval(approvalId: string, req: ApprovalReplyRequest): Promise<ApprovalReplyResponse> {
    return this.request(() =>
      this.http.post(`/approvals/${encodeURIComponent(approvalId)}/reply`, req),
    );
  }

  getSettings(): Promise<GlobalSettings> {
    return this.request(() => this.http.get('/settings'));
  }

  patchSettings(req: PatchGlobalSettingsRequest): Promise<GlobalSettings> {
    return this.request(() => this.http.patch('/settings', req));
  }

  getCapabilities(): Promise<CapabilitiesResponse> {
    return this.request(() => this.http.get('/capabilities'));
  }

  codexLogin(action: 'start' | 'status' | 'cancel'): Promise<LoginStatus> {
    return this.request(() => this.http.post('/connection/login/' + action, {}));
  }

  reuseHostLogin(): Promise<CapabilitiesResponse> {
    return this.request(() => this.http.post('/connection/reuse', {}, { timeout: 60_000 }));
  }

  logoutCodex(): Promise<CapabilitiesResponse> {
    return this.request(() => this.http.post('/connection/logout', {}));
  }

  checkConnection(): Promise<CapabilitiesResponse> {
    return this.request(() => this.http.post('/connection/check', {}, { timeout: 60_000 }));
  }

  getBranchUsage(branchId: string): Promise<UsageSnapshot> {
    return this.request(() => this.http.get(`/branches/${encodeURIComponent(branchId)}/usage`));
  }

  exportTree(treeId: string): Promise<TreeExportPayload> {
    return this.request(() => this.http.get(`/trees/${encodeURIComponent(treeId)}/export`));
  }

  async listBackups(): Promise<BackupRecord[]> {
    const data = await this.request<BackupRecord[] | { backups: BackupRecord[] }>(() =>
      this.http.get('/backups'),
    );
    return Array.isArray(data) ? data : (data.backups ?? []);
  }

  createBackup(): Promise<BackupRecord> {
    return this.request(() => this.http.post('/backups', {}));
  }

  restoreBackup(backupId: string, req: RestoreBackupRequest): Promise<RestoreBackupResponse> {
    return this.request(() =>
      this.http.post(`/backups/${encodeURIComponent(backupId)}/restore`, req),
    );
  }

  async listBranchDrafts(branchId: string): Promise<DraftRecord[]> {
    const data = await this.request<DraftRecord[] | { drafts: DraftRecord[] }>(() =>
      this.http.get(`/branches/${encodeURIComponent(branchId)}/drafts`),
    );
    return Array.isArray(data) ? data : (data.drafts ?? []);
  }

  createBranchDraft(branchId: string, req: CreateDraftRequest): Promise<DraftRecord> {
    return this.request(() =>
      this.http.post(`/branches/${encodeURIComponent(branchId)}/drafts`, req),
    );
  }

  getDraft(draftId: string): Promise<DraftRecord> {
    return this.request(() => this.http.get(`/drafts/${encodeURIComponent(draftId)}`));
  }

  patchDraft(draftId: string, req: PatchDraftRequest, draftRevision: number): Promise<DraftRecord> {
    return this.request(() =>
      this.http.patch(`/drafts/${encodeURIComponent(draftId)}`, req, {
        headers: { 'If-Match': String(draftRevision) },
      }),
    );
  }

  async deleteDraft(draftId: string, draftRevision: number): Promise<void> {
    await this.request(() =>
      this.http.delete(`/drafts/${encodeURIComponent(draftId)}`, {
        headers: { 'If-Match': String(draftRevision) },
      }),
    );
  }

  async reserveDraftUpload(
    draftId: string,
    uploadId: string,
    req: ReserveUploadRequest,
  ): Promise<UploadMutationResult> {
    const res = await this.requestWithResponse<UploadRecord>(() =>
      this.http.put(
        `/drafts/${encodeURIComponent(draftId)}/uploads/${encodeURIComponent(uploadId)}`,
        req,
      ),
    );
    return {
      upload: res.data,
      draftRevision: parseDraftRevisionHeader(res.headers as Record<string, unknown>),
    };
  }

  uploadDraftContent(
    draftId: string,
    uploadId: string,
    file: Blob,
    options: UploadContentOptions = {},
  ): Promise<UploadMutationResult> {
    return new Promise<UploadMutationResult>((resolve, reject) => {
      if (options.signal?.aborted) {
        reject(
          new ApiError(0, {
            code: 'UPLOAD_INTERRUPTED',
            message: '上传已取消',
            retryable: false,
          }),
        );
        return;
      }

      const xhr = new XMLHttpRequest();
      const url = `${this.baseURL}/drafts/${encodeURIComponent(draftId)}/uploads/${encodeURIComponent(uploadId)}/content`;

      const cleanupAbort = () => {
        options.signal?.removeEventListener('abort', onAbort);
      };

      const onAbort = () => {
        xhr.abort();
      };

      if (options.signal) {
        options.signal.addEventListener('abort', onAbort, { once: true });
      }

      xhr.upload.onprogress = (ev) => {
        const total = ev.lengthComputable && ev.total > 0 ? ev.total : file.size;
        options.onProgress?.(Math.min(ev.loaded, total), total);
      };

      xhr.onerror = () => {
        cleanupAbort();
        reject(
          new ApiError(0, {
            code: 'NETWORK_ERROR',
            message: '上传连接中断，正在核对上传状态。',
            retryable: true,
          }),
        );
      };

      xhr.onabort = () => {
        cleanupAbort();
        reject(
          new ApiError(0, {
            code: 'UPLOAD_INTERRUPTED',
            message: '上传已取消',
            retryable: false,
          }),
        );
      };

      xhr.onload = () => {
        cleanupAbort();
        const status = xhr.status;
        const headerRevRaw = xhr.getResponseHeader('X-Draft-Revision');
        const draftRevision =
          headerRevRaw && Number.isInteger(Number(headerRevRaw)) && Number(headerRevRaw) > 0
            ? Number(headerRevRaw)
            : null;

        let parsedBody: unknown = null;
        if (xhr.responseText) {
          try {
            parsedBody = JSON.parse(xhr.responseText);
          } catch {
            parsedBody = null;
          }
        }

        if (status >= 200 && status < 300 && parsedBody && typeof parsedBody === 'object') {
          resolve({
            upload: parsedBody as UploadRecord,
            draftRevision,
          });
          return;
        }

        const errData = (parsedBody && typeof parsedBody === 'object'
          ? parsedBody
          : {}) as Partial<ApiErrorPayload>;
        const code = normalizeErrorCode(errData.code, status);
        reject(
          new ApiError(status, {
            code,
            message:
              typeof errData.message === 'string' && errData.message.trim().length > 0
                ? errData.message
                : '',
            retryable: typeof errData.retryable === 'boolean' ? errData.retryable : status >= 500,
            details: errData.details,
          }),
        );
      };

      xhr.open('PUT', url, true);
      xhr.withCredentials = true;
      xhr.setRequestHeader('Content-Type', 'application/octet-stream');
      xhr.send(file);
    });
  }

  async deleteDraftUpload(draftId: string, uploadId: string): Promise<UploadDeleteResult> {
    const res = await this.requestWithResponse<void>(() =>
      this.http.delete(
        `/drafts/${encodeURIComponent(draftId)}/uploads/${encodeURIComponent(uploadId)}`,
      ),
    );
    return {
      draftRevision: parseDraftRevisionHeader(res.headers as Record<string, unknown>),
    };
  }

  getBranchAttachments(
    branchId: string,
    query?: AttachmentContextQuery,
  ): Promise<BranchAttachmentsResponse> {
    return this.request(() =>
      this.http.get(`/branches/${encodeURIComponent(branchId)}/attachments`, {
        params: buildAttachmentQueryParams(query),
      }),
    );
  }

  async getAttachmentContent(
    branchId: string,
    attachmentId: string,
    query?: AttachmentContextQuery,
    signal?: AbortSignal,
  ): Promise<AttachmentContentResult> {
    try {
      const res = await this.http.get<Blob>(
        `/branches/${encodeURIComponent(branchId)}/attachments/${encodeURIComponent(attachmentId)}/content`,
        {
          params: buildAttachmentQueryParams(query),
          responseType: 'blob',
          signal,
        },
      );
      const rawType = res.headers?.['content-type'];
      const contentType =
        typeof rawType === 'string' && rawType.trim()
          ? rawType.split(';')[0].trim().toLowerCase()
          : res.data.type || 'application/octet-stream';
      return {
        blob: res.data,
        contentType,
      };
    } catch (err) {
      if (axios.isAxiosError(err) && err.response?.data instanceof Blob) {
        try {
          const text = await err.response.data.text();
          const parsed = JSON.parse(text) as Partial<ApiErrorPayload>;
          const status = err.response.status;
          const code = normalizeErrorCode(parsed.code, status);
          throw new ApiError(status, {
            code,
            message: typeof parsed.message === 'string' ? parsed.message : '',
            retryable: typeof parsed.retryable === 'boolean' ? parsed.retryable : status >= 500,
            details: parsed.details,
          });
        } catch (inner) {
          if (inner instanceof ApiError) throw inner;
        }
      }
      throw normalizeApiError(err);
    }
  }
}
