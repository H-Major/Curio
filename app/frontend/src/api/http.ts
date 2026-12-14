import axios, { type AxiosInstance } from 'axios';
import { projectBranchPreview } from '@/lib/branchPreview';
import { ApiError, normalizeApiError } from './errors';
import type {
  ApprovalReplyRequest,
  ApprovalReplyResponse,
  AsyncRequestStatus,
  BackupRecord,
  BranchDetail,
  BranchPreview,
  CancelRunRequest,
  CapabilitiesResponse,
  CreateChildBranchAccepted,
  CreateChildBranchRequest,
  CreateTreeRequest,
  CreateTreeResponse,
  GlobalSettings,
  PatchGlobalSettingsRequest,
  RegenerateAccepted,
  RegenerateMessageRequest,
  RenameBranchResponse,
  RenameRequest,
  RenameTreeResponse,
  RestoreBackupRequest,
  RestoreBackupResponse,
  RetryRunAccepted,
  RunSnapshot,
  SubmitQuestionAccepted,
  SubmitQuestionRequest,
  TreeDetail,
  TreeExportPayload,
  TreeSummary,
  UsageSnapshot,
  VersionLookupResponse,
} from '@/types/api';

export interface CurioApiClient {
  listTrees(): Promise<TreeSummary[]>;
  createTree(req: CreateTreeRequest): Promise<CreateTreeResponse>;
  getTree(treeId: string): Promise<TreeDetail>;
  renameTree(treeId: string, req: RenameRequest): Promise<RenameTreeResponse>;
  deleteTree(treeId: string, revision: number): Promise<void>;

  renameBranch(branchId: string, req: RenameRequest): Promise<RenameBranchResponse>;
  deleteBranch(branchId: string, revision: number): Promise<void>;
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
  checkConnection(): Promise<CapabilitiesResponse>;
  getBranchUsage(branchId: string): Promise<UsageSnapshot>;
  exportTree(treeId: string): Promise<TreeExportPayload>;

  listBackups(): Promise<BackupRecord[]>;
  createBackup(): Promise<BackupRecord>;
  restoreBackup(backupId: string, req: RestoreBackupRequest): Promise<RestoreBackupResponse>;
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

  constructor(baseURL = resolveApiBaseUrl()) {
    this.http = axios.create({
      baseURL,
      timeout: 30_000,
      headers: {
        'Content-Type': 'application/json',
      },
      withCredentials: true,
    });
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
    return this.request(() => this.http.post('/trees', req));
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

  checkConnection(): Promise<CapabilitiesResponse> {
    return this.request(() => this.http.post('/connection/check', {}));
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
}
