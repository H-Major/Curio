import { isPreviewImageMime } from '@/engine/attachmentRules';
import { getActivePinia } from 'pinia';
import type {
  CatalogCommand,
  CatalogConditions,
  CatalogResult,
  Directory,
  Impact,
  ImpactKind,
  TreeList,
  LegacyTitles,
  ProjectExport,
  AccountCapabilities,
  ModelQuery,
  ModelSlice,
  AccountHarnessV2,
  AccountSettings,
  PersonalPatch,
} from '@/types/api';
import axios, { type AxiosInstance, type AxiosResponse } from 'axios';
import { projectBranchPreview } from '@/lib/branchPreview';
import { reloadLibrary } from '@/lib/workspaceAccess';
import { ApiError, responseError } from './errors';
import {
  apiReferrerPolicy,
  connectionCheckTimeout,
  quotaTimeout,
  rejection,
  type IdentityClient,
} from './auth';
import type {
  ApprovalReplyRequest,
  ApprovalReplyResponse,
  AsyncRequestStatus,
  CommandOperation,
  ReceiptResult,
  AttachmentContextQuery,
  BackupRecord,
  BranchAttachmentsResponse,
  BranchActivityResponse,
  BranchRead,
  BranchSyncResponse,
  BranchDetail,
  BranchPreview,
  BranchTodoResponse,
  CancelRunRequest,
  CreateChildBranchAccepted,
  CreateChildBranchRequest,
  SessionCandidate,
  ChildDraftSummary,
  CreateDraftRequest,
  DraftRecord,
  MarkBranchReadResponse,
  PatchDraftRequest,
  RegenerateAccepted,
  RegenerateMessageRequest,
  RenameBranchResponse,
  RenameRequest,
  ReserveUploadRequest,
  RestoreBackupRequest,
  RestoreBackupResponse,
  QuestionEdit,
  RetryRunAccepted,
  RunSnapshot,
  SubmitQuestionAccepted,
  SubmitQuestionRequest,
  TreeDetail,
  UploadRecord,
  QuotaUsage,
  UsageSnapshot,
  VersionLookupResponse,
} from '@/types/api';

import type { QueueCommand, QueueReceipt, QueueResult, QueueSnapshot } from '@/types/api';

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

export interface PublicDomainUpdate {
  previous: string[];
  domains: string[];
}

export interface CurioApiClient {
  questionQueue(id: string): Promise<QueueSnapshot>;
  queueCommand(id: string, cmd: QueueCommand, revision: number, key: string): Promise<QueueReceipt>;
  queueReceipt(id: string, operation: QueueReceipt['operation'], key: string): Promise<QueueResult>;
  sideChat?: import('@/types/sideChat').SideRequest;
  execution?<T>(id: string, path: string, data?: object, signal?: AbortSignal): Promise<T>;
  executionMedia?(
    id: string,
    media: string,
    variant: 'thumb' | 'original',
    signal?: AbortSignal,
  ): Promise<Blob>;
  development<T>(path: string, data: object, signal?: AbortSignal): Promise<T>;
  getPersonalSettings(): Promise<AccountSettings>;
  patchPersonalSettings(req: PersonalPatch, revision: number): Promise<AccountSettings>;
  getAccountCapabilities(firstUse?: boolean): Promise<AccountCapabilities>;
  queryModels(h: string, query: ModelQuery): Promise<ModelSlice<AccountHarnessV2['models'][number]>>;
  setLibrary(id: string): void;
  listProjects(state?: 'active' | 'archived', sidebar?: string): Promise<Directory>;
  listTrees(projectId: string, flatLimit?: number, flatTarget?: string): Promise<TreeList>;
  legacyTitles(id: string): Promise<LegacyTitles>;
  impact(kind: ImpactKind, id: string): Promise<Impact>;
  catalog(action: CatalogCommand, conditions: CatalogConditions): Promise<CatalogResult>;
  exportProject(id: string): Promise<ProjectExport>;
  getTree(treeId: string): Promise<TreeDetail>;

  renameBranch(branchId: string, req: RenameRequest): Promise<RenameBranchResponse>;
  setBranchTodo(branchId: string, todo: boolean): Promise<BranchTodoResponse>;
  markBranchRead(branchId: string, eventVersion: number): Promise<MarkBranchReadResponse>;
  deleteBranch(branchId: string, revision: number): Promise<void>;
  savePreference(
    id: string,
    req: import('@/types/api').NodePreference,
  ): Promise<import('@/types/api').NodePreference>;
  cancelPreparation(id: string): Promise<AsyncRequestStatus>;
  sessionCandidates(peers?: { library: string; machine: string }[]): Promise<SessionCandidate[]>;
  sessionReferences(branch: string): Promise<SessionCandidate[]>;
  revokeReference(branch: string, reference: string): Promise<void>;
  getBranch(branchId: string): Promise<BranchDetail>;
  getSwitchHistory(id: string, params?: {before?: string; after?: string; at?: string}): Promise<import('@/types/api').SwitchPage>;
  syncBranch(branchId: string, read: BranchRead, base?: string, signal?: AbortSignal): Promise<BranchSyncResponse>;
  getBranchActivity(branchId: string): Promise<BranchActivityResponse>;
  getBranchPreview(branchId: string, allowLegacy?: boolean): Promise<BranchPreview>;
  getVersion(versionId: string): Promise<VersionLookupResponse>;

  createChildBranch(
    branchId: string,
    req: CreateChildBranchRequest,
    idempotencyKey: string,
  ): Promise<CreateChildBranchAccepted>;
  getRequest(requestId: string): Promise<AsyncRequestStatus>;
  resolveReceipt(
    branchId: string, operation: CommandOperation, key: string, closeIfMissing: boolean,
  ): Promise<ReceiptResult>;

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
  retryRun(
    runId: string,
    idempotencyKey: string,
    developmentId?: string,
    edit?: QuestionEdit,
  ): Promise<RetryRunAccepted>;
  cancelRun(runId: string, req: CancelRunRequest): Promise<RunSnapshot>;
  getRun(runId: string): Promise<RunSnapshot>;
  replyApproval(approvalId: string, req: ApprovalReplyRequest): Promise<ApprovalReplyResponse>;

  getQuota(harnessId: string, model: string): Promise<QuotaUsage>;
  getBranchUsage(branchId: string): Promise<UsageSnapshot>;

  listBackups(): Promise<BackupRecord[]>;
  createBackup(): Promise<BackupRecord>;
  restoreBackup(backupId: string, req: RestoreBackupRequest): Promise<RestoreBackupResponse>;

  // 文件处理：草稿、三阶段分文件上传、授权清单与受控原件（接口设计 §6）
  listChildDrafts(treeId: string): Promise<ChildDraftSummary[]>;
  listBranchDrafts(branchId: string, signal?: AbortSignal): Promise<DraftRecord[]>;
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
    download?: boolean,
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
  if ('run_id' in query) return { run_id: query.run_id };
  if ('queue_item_id' in query) return { queue_item_id: query.queue_item_id };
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

function requestError(err: unknown) {
  if (axios.isCancel(err)) return new DOMException('操作已中止', 'AbortError');
  if (err instanceof DOMException && err.name === 'AbortError') return err;
  if (err instanceof ApiError) return err;
  if (axios.isAxiosError(err) && err.response) {
    const { status, data, headers } = err.response;
    return responseError(status, data, headers?.['retry-after']);
  }
  return responseError(0);
}

function aborted(): never {
  throw new DOMException('操作已中止', 'AbortError');
}

// The deployment worker can spend up to 60 s reading a mount or running Git.
// Leave room for the round trip without extending the deadline of interactive I/O.
const directoryTimeout = 90_000;

export class RealHttpClient implements CurioApiClient {
  private readonly http: AxiosInstance;
  private get baseURL() {
    return this.identity?.endpoint?.base ?? '/api/v1'
  }
  private readonly changed: () => void;
  private readonly lifetime = new AbortController();

  constructor(
    baseURL = '/api/v1',
    private readonly identity?: IdentityClient,
  ) {
    if (baseURL !== '/api/v1') throw new TypeError('无效服务入口');
    this.changed = identity?.endpoint?.changed ?? (() => reloadLibrary(pinia));
    const pinia = getActivePinia();
    if (identity?.endpoint) this.library = identity.endpoint.library;
    identity?.signal.addEventListener('abort', () => this.close(), { once: true });
    this.http = axios.create({
      baseURL: this.baseURL,
      timeout: 30_000,
      headers: { 'Content-Type': 'application/json', 'X-Harness-Contract': '2' },
      withXSRFToken: false,
      fetchOptions: {
        cache: 'no-store',
        mode: 'same-origin',
        redirect: 'error',
      },
      validateStatus: () => true,
      transformResponse: [(value) => value],
      adapter: async (config) => {
        const method = config.method!.toUpperCase();
        const path = config.url!;
        const personal =
          (/^\/(?:connection|security)\//.test(path) && !path.endsWith('/models/query')) ||
          path === '/settings/public-domains' ||
          path === '/settings/tunnel-port';
        const send = axios.getAdapter('fetch');
        return this.run(
          method,
          !personal && (method !== 'GET' || path.endsWith('/sync') || path.endsWith('/switch-history') || path.startsWith('/side-chats/')),
          async (headers, signal) => {
            const previous = config.headers.get('X-Library-Id');
            if (previous && previous !== this.library) aborted();
            const outgoing = new axios.AxiosHeaders(config.headers);
            outgoing.delete(['X-Curio-Activity', 'X-CSRF-Token', 'X-Session-Id']);
            if (personal && !identity?.endpoint) outgoing.delete('X-Library-Id');
            headers.forEach((value, key) => {
              if (identity?.endpoint || !personal || key !== 'x-library-id') outgoing.set(key, value);
            });
            const external = config.signal;
            const response = await send({
              ...config,
              baseURL:this.baseURL,
              fetchOptions: { ...config.fetchOptions, referrerPolicy: apiReferrerPolicy(method) },
              headers: outgoing,
              signal: external instanceof AbortSignal && AbortSignal.any
                ? AbortSignal.any([signal, external])
                : signal,
            });
            if (response.status === 204) return response;
            let payload: unknown;
            if (/^application\/json(?:;|$)/i.test(String(response.headers['content-type'] ?? ''))) {
              try {
                payload = JSON.parse(response.data);
              } catch {
                /* upstream text is not a valid result */
              }
            }
            if (response.status < 200 || response.status >= 300)
              throw responseError(response.status, payload, response.headers['retry-after']);
            if (!payload || typeof payload !== 'object') throw responseError(503);
            response.data = payload;
            return response;
          },
          method === 'POST' &&
            /^\/(branches\/[^/]+\/(questions|children|receipt)|messages\/[^/]+\/regenerate|runs\/[^/]+\/(retry|cancel)|requests\/[^/]+\/cancel)$/.test(path),
        );
      },
    });
  }

  close() {
    this.lifetime.abort();
    this.library = '';
    delete this.http.defaults.headers.common['X-Library-Id'];
  }

  private async run<T>(
    method: string,
    requireLibrary: boolean,
    operation: (headers: Headers, signal: AbortSignal) => Promise<T>,
    managedCommand = false,
  ): Promise<T> {
    const library = this.library;
    const signal = this.lifetime.signal;
    if (signal.aborted || !this.identity || (requireLibrary && !library)) aborted();
    try {
      const result = await this.identity.authorized(method, async (headers) => {
        if (signal.aborted || (library && library !== this.library)) aborted();
        if (library) headers.set('X-Library-Id', library);
        try {
          return await operation(headers, signal);
        } catch (error) {
          if (signal.aborted || (library && library !== this.library)) aborted();
          throw requestError(error);
        }
      }, managedCommand);
      if (signal.aborted || (library && library !== this.library)) aborted();
      return result;
    } catch (error) {
      if (error instanceof ApiError && error.code === 'LIBRARY_CHANGED') this.changed();
      throw error;
    }
  }

  private download<T>(
    path: string,
    read: (response: Response, type: string) => Promise<T>,
    external?: AbortSignal,
  ) {
    return this.run('GET', true, async (headers, signal) => {
      const controller = new AbortController();
      const cancel = () => controller.abort();
      if (external?.aborted) aborted();
      signal.addEventListener('abort', cancel, { once: true });
      external?.addEventListener('abort', cancel, { once: true });
      try {
        const response = await fetch(this.baseURL + path, {
          mode: 'same-origin',
          credentials: 'same-origin',
          redirect: 'error',
          cache: 'no-store',
          referrerPolicy: 'no-referrer',
          headers,
          signal: controller.signal,
        });
        if (!response.ok) throw await rejection(response);
        if (response.status !== 200) throw responseError(503);
        const type = response.headers.get('content-type')?.split(';')[0].trim().toLowerCase();
        if (!type) throw responseError(503);
        const result = await read(response, type);
        if (controller.signal.aborted) aborted();
        return result;
      } catch (error) {
        if (controller.signal.aborted) aborted();
        if (error instanceof ApiError) throw error;
        throw responseError(0);
      } finally {
        signal.removeEventListener('abort', cancel);
        external?.removeEventListener('abort', cancel);
      }
    });
  }

  private async requestWithResponse<T>(
    fn: () => Promise<AxiosResponse<T>>,
  ): Promise<AxiosResponse<T>> {
    try {
      return await fn();
    } catch (err) {
      throw requestError(err);
    }
  }

  private async request<T>(fn: () => Promise<{ data: T }>): Promise<T> {
    try {
      const res = await fn();
      return res.data;
    } catch (err) {
      throw requestError(err);
    }
  }

  sideChat: import('@/types/sideChat').SideRequest = (method, url, data, signal) =>
    this.request(() =>
      this.http.request({
        method, url, data, signal,
        ...(method === 'PUT' && {
          headers: { 'Content-Type': 'application/octet-stream' }, timeout: 0,
        }),
      }),
    );

  execution<T>(id: string, path: string, data?: object, signal?: AbortSignal): Promise<T> {
    return this.request<T>(() =>
      this.http.request({
        method: data ? 'POST' : 'GET',
        url: '/executions/' + encodeURIComponent(id) + '/' + path,
        data,
        signal,
      }),
    );
  }

  executionMedia(id: string, media: string, variant: 'thumb' | 'original', signal?: AbortSignal) {
    return this.download(
      '/executions/' +
        encodeURIComponent(id) +
        '/media/' +
        encodeURIComponent(media) +
        '?variant=' +
        variant,
      async (response, type) => {
        if (!isPreviewImageMime(type)) throw responseError(415);
        return response.blob();
      },
      signal,
    );
  }

  development<T>(path: string, data: object, signal?: AbortSignal): Promise<T> {
    return this.request<T>(() =>
      this.http.request({
        method: path.startsWith('/projects/') ? 'PUT' : 'POST',
        url: path,
        ...((path.startsWith('/development/directories') ||
          path.startsWith('/development/sessions/') ||
          path === '/development/files' ||
          path.endsWith('/working-directory')) && { timeout: directoryTimeout }),
        data,
        signal,
      }),
    );
  }

  private library = '';
  get libraryId() {
    return this.library;
  }
  setLibrary(id: string) {
    if (this.lifetime.signal.aborted) return;
    if (this.library && this.library !== id) return this.changed();
    this.library = id;
    this.http.defaults.headers.common['X-Library-Id'] = id;
  }

  listProjects(state: 'active' | 'archived' = 'active', sidebar?: string): Promise<Directory> {
    return this.requestWithResponse<Directory>(() =>
      this.http.get('/projects', {
        params: { state },
        headers: sidebar ? { 'X-Curio-Sidebar': sidebar } : undefined,
      }),
    ).then(({ data, headers }) => ({
      ...data,
      branchSync: state === 'active' && headers['x-curio-branch-sync'] === '1',
    }));
  }
  listTrees(projectId: string, flatLimit = 0, flatTarget?: string): Promise<TreeList> {
    const params = { project_id: projectId, flat_limit: flatLimit || undefined, flat_target: flatTarget };
    return this.request(() => this.http.get('/trees', { params }));
  }
  legacyTitles(id: string): Promise<LegacyTitles> {
    return this.request(() => this.http.get('/trees/' + encodeURIComponent(id) + '/legacy-titles'));
  }
  impact(action: ImpactKind, id: string): Promise<Impact> {
    const type = action === 'delete_tree' ? 'trees' : 'projects';
    return this.request(() =>
      this.http.get('/' + type + '/' + encodeURIComponent(id) + '/impact', { params: { action } }),
    );
  }
  exportProject(id: string): Promise<ProjectExport> {
    return this.download(
      '/projects/' + encodeURIComponent(id) + '/export',
      async (response, type) => {
        if (type !== 'application/json') throw responseError(503);
        const result: ProjectExport = await response.json();
        if (
          result?.kind !== 'project' ||
          result.export_version !== 4 ||
          result.project?.id !== id ||
          !Array.isArray(result.trees)
        )
          throw responseError(503);
        return result;
      },
    );
  }
  catalog(action: CatalogCommand, conditions: CatalogConditions): Promise<CatalogResult> {
    const headers: Record<string, string> = {
      'Idempotency-Key': conditions.key,
      'X-Library-Id': conditions.library,
    };
    const id = 'id' in action ? encodeURIComponent(action.id) : '';
    const send = (method: string, url: string, data?: unknown) =>
      this.request<CatalogResult>(() =>
        this.http.request({
          method,
          url,
          data,
          headers,
          ...(action.kind === 'import_projects' || (action.kind === 'create_project' && action.working_directory)
            ? { timeout: directoryTimeout }
            : {}),
        }),
      );
    if (action.kind === 'undo') return send('post', '/catalog-operations/' + id + '/undo');
    if (action.kind === 'rename_tree') return send('patch', '/trees/' + id, action.body);
    if (action.kind === 'confirm') {
      const view = action.impact;
      headers['X-Impact-Digest'] = view.impact_digest;
      if (view.tree_id) {
        headers['If-Match'] = String(view.tree_revision);
        return send('delete', '/trees/' + encodeURIComponent(view.tree_id));
      }
      const path = '/projects/' + encodeURIComponent(view.project_id);
      return view.action === 'archive_project'
        ? send('post', path + '/archive')
        : send('delete', path);
    }
    headers['X-Catalog-Revision'] = String(conditions.revision);
    switch (action.kind) {
      case 'import_projects':
        return send('post', '/projects', { imports: action.imports });
      case 'create_project':
        return send('post', '/projects', {
          title: action.title,
          ...(action.import_id ? { import_id: action.import_id } : {}),
          ...(action.working_directory ? { working_directory: action.working_directory } : {}),
        });
      case 'color_project':
        return send('patch', '/projects/' + id, { icon_color: action.icon_color });
      case 'rename_project':
        return send('patch', '/projects/' + id, { title: action.title });
      case 'project_order':
        return send('put', '/projects/order', {
          project_ids: action.ids,
          moved_project_id: action.moved_project_id,
        });
      case 'create_tree':
        return send('post', '/trees', action.body);
      case 'restore_project':
        return send('post', '/projects/' + id + '/restore');
      case 'move_tree':
        headers['If-Match'] = String(action.revision);
        return send('post', '/trees/' + id + '/move', {
          source_project_id: action.from,
          target_project_id: action.to,
        });
    }
  }

  getTree(treeId: string): Promise<TreeDetail> {
    return this.request(() => this.http.get(`/trees/${encodeURIComponent(treeId)}`));
  }

  renameBranch(branchId: string, req: RenameRequest): Promise<RenameBranchResponse> {
    return this.request(() => this.http.patch(`/branches/${encodeURIComponent(branchId)}`, req));
  }

  setBranchTodo(branchId: string, todo: boolean): Promise<BranchTodoResponse> {
    return this.request(() =>
      this.http.patch(`/branches/${encodeURIComponent(branchId)}/todo`, { todo }),
    );
  }

  markBranchRead(branchId: string, eventVersion: number): Promise<MarkBranchReadResponse> {
    return this.request(() =>
      this.http.post(`/branches/${encodeURIComponent(branchId)}/read`, {
        event_version: eventVersion,
      }),
    );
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
  getSwitchHistory(id: string, params = {}): Promise<import('@/types/api').SwitchPage> {
    return this.request(() => this.http.get(`/branches/${encodeURIComponent(id)}/switch-history`, {params}));
  }

  sessionCandidates(peers?: { library: string; machine: string }[]): Promise<SessionCandidate[]> {
    return this.request(() =>
      peers?.length ? this.http.post('/branches', { peers }) : this.http.get('/branches'),
    );
  }

  sessionReferences(branch: string): Promise<SessionCandidate[]> {
    return this.request(() => this.http.get(`/branches/${encodeURIComponent(branch)}/references`));
  }

  revokeReference(branch: string, reference: string): Promise<void> {
    return this.request(() =>
      this.http.delete(`/branches/${encodeURIComponent(branch)}/references/${encodeURIComponent(reference)}`),
    );
  }

  getBranch(branchId: string): Promise<BranchDetail> {
    return this.request(() => this.http.get(`/branches/${encodeURIComponent(branchId)}`));
  }

  syncBranch(branchId: string, read: BranchRead, base?: string, signal?: AbortSignal): Promise<BranchSyncResponse> {
    return this.request(() =>
      this.http.get(`/branches/${encodeURIComponent(branchId)}/sync`, {
        params: read,
        signal,
        headers: base ? { 'X-Branch-Base': base } : {},
      }),
    );
  }

  getBranchActivity(branchId: string): Promise<BranchActivityResponse> {
    return this.request(() =>
      this.http.get(`/branches/${encodeURIComponent(branchId)}/sync`, {
        params: { mode: 'activity' },
      }),
    );
  }

  async getBranchPreview(branchId: string, allowLegacy = true): Promise<BranchPreview> {
    try {
      return await this.request<BranchPreview>(() =>
        this.http.get(`/branches/${encodeURIComponent(branchId)}/preview`),
      );
    } catch (err) {
      // 后端尚未实现 /preview 端点时平滑回退到 getBranch 并本地按契约投影
      if (allowLegacy && err instanceof ApiError && (err.status === 404 || err.status === 405)) {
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

  questionQueue(id: string): Promise<QueueSnapshot> {
    return this.request(() => this.http.get(`/branches/${encodeURIComponent(id)}/question-queue`));
  }
  queueCommand(
    id: string,
    cmd: QueueCommand,
    revision: number,
    key: string,
  ): Promise<QueueReceipt> {
    const path =
      'item' in cmd
        ? `/${encodeURIComponent(cmd.item)}/${cmd.action}`
        : cmd.action === 'resume'
          ? '/resume'
          : '';
    return this.request(() =>
      this.http.post(
        `/branches/${encodeURIComponent(id)}/question-queue${path}`,
        { ...cmd.body, queue_revision: revision },
        { headers: { 'Idempotency-Key': key } },
      ),
    );
  }
  queueReceipt(
    id: string,
    operation: QueueReceipt['operation'],
    key: string,
  ): Promise<QueueResult> {
    return this.request(() =>
      this.http.post(
        `/branches/${encodeURIComponent(id)}/receipt`,
        { operation, close_if_missing: true },
        { headers: { 'Idempotency-Key': key } },
      ),
    );
  }

  getRequest(requestId: string): Promise<AsyncRequestStatus> {
    return this.request(() => this.http.get(`/requests/${encodeURIComponent(requestId)}`));
  }

  resolveReceipt(
    branchId: string, operation: CommandOperation, key: string, closeIfMissing: boolean,
  ): Promise<ReceiptResult> {
    return this.request(() =>
      this.http.post(
        `/branches/${encodeURIComponent(branchId)}/receipt`,
        { operation, close_if_missing: closeIfMissing },
        { headers: { 'Idempotency-Key': key } },
      ),
    );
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

  retryRun(
    runId: string,
    idempotencyKey: string,
    developmentId?: string,
    edit?: QuestionEdit,
  ): Promise<RetryRunAccepted> {
    return this.request(() =>
      this.http.post(
        `/runs/${encodeURIComponent(runId)}/retry`,
        { development_id: developmentId, edit },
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

  getPersonalSettings(): Promise<AccountSettings> {
    return this.request(() => this.http.get('/settings'));
  }

  patchPersonalSettings(req: PersonalPatch, revision: number): Promise<AccountSettings> {
    return this.request(() => this.http.patch('/settings', req, {
      headers: { 'If-Match': '"' + revision + '"' },
    }));
  }

  getAccountCapabilities(firstUse = false): Promise<AccountCapabilities> {
    return this.request(() =>
      this.http.get('/capabilities', {
        headers: { 'X-Model-Catalog': 'paged' },
        params: firstUse ? { first_use: true } : undefined,
      }),
    );
  }

  queryModels(h: string, query: ModelQuery): Promise<ModelSlice<AccountHarnessV2['models'][number]>> {
    return this.request(() =>
      this.http.post(
        '/connection/' + encodeURIComponent(h) + '/models/query',
        { ...query, view: 'capabilities' },
        {
          headers: { 'X-Model-Catalog': 'paged' },
          // Only prepare can wait for program verification and online discovery.
          ...(query.prepare && { timeout: connectionCheckTimeout(h) }),
        },
      ),
    );
  }

  getQuota(harnessId: string, model: string): Promise<QuotaUsage> {
    return this.request(() =>
      this.http.post(
        '/usage/quota',
        { harness_id: harnessId, model },
        { timeout: quotaTimeout(harnessId) },
      ),
    );
  }
  getBranchUsage(branchId: string): Promise<UsageSnapshot> {
    return this.request(() => this.http.get(`/branches/${encodeURIComponent(branchId)}/usage`));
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

  listChildDrafts(treeId: string): Promise<ChildDraftSummary[]> {
    return this.request(() => this.http.get(`/trees/${encodeURIComponent(treeId)}/child-drafts`));
  }

  async listBranchDrafts(branchId: string, signal?: AbortSignal): Promise<DraftRecord[]> {
    const data = await this.request<DraftRecord[] | { drafts: DraftRecord[] }>(() =>
      this.http.get(`/branches/${encodeURIComponent(branchId)}/drafts`, { signal }),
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
    return this.run(
      'PUT',
      true,
      (headers, signal) =>
        new Promise<UploadMutationResult>((resolve, reject) => {
          if (options.signal?.aborted) aborted();
          const xhr = new XMLHttpRequest();
          const url = `${this.baseURL}/drafts/${encodeURIComponent(draftId)}/uploads/${encodeURIComponent(uploadId)}/content`;
          const cancel = () => xhr.abort();
          const cleanup = () => {
            options.signal?.removeEventListener('abort', cancel);
            signal.removeEventListener('abort', cancel);
          };
          xhr.upload.onprogress = (ev) => {
            if (signal.aborted || options.signal?.aborted) return;
            const total = ev.lengthComputable && ev.total > 0 ? ev.total : file.size;
            options.onProgress?.(Math.min(ev.loaded, total), total);
          };
          xhr.onerror = xhr.ontimeout = () => {
            cleanup();
            reject(responseError(0));
          };
          xhr.onabort = () => {
            cleanup();
            reject(
              new ApiError(0, {
                code: 'UPLOAD_INTERRUPTED',
                message: '上传已取消',
                retryable: false,
              }),
            );
          };
          xhr.onload = () => {
            cleanup();
            let body;
            try {
              body = JSON.parse(xhr.responseText);
            } catch {
              /* ignore untrusted text */
            }
            if (xhr.status !== 200)
              return reject(responseError(xhr.status, body, xhr.getResponseHeader('Retry-After')));
            if (
              !/^application\/json(?:;|$)/i.test(xhr.getResponseHeader('Content-Type') ?? '') ||
              body?.upload_id !== uploadId ||
              body.state !== 'ready'
            )
              return reject(responseError(503));
            resolve({
              upload: body,
              draftRevision: parseDraftRevisionHeader({
                'X-Draft-Revision': xhr.getResponseHeader('X-Draft-Revision'),
              }),
            });
          };
          xhr.open('PUT', url, true);
          headers.forEach((value, key) => xhr.setRequestHeader(key, value));
          xhr.setRequestHeader('Content-Type', 'application/octet-stream');
          signal.addEventListener('abort', cancel, { once: true });
          options.signal?.addEventListener('abort', cancel, { once: true });
          try {
            xhr.send(file);
          } catch {
            cleanup();
            reject(responseError(0));
          }
        }),
    );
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
    download = false,
  ): Promise<AttachmentContentResult> {
    const queryParams = new URLSearchParams(buildAttachmentQueryParams(query));
    if (download) queryParams.set('download','true');
    const params = queryParams.toString();
    const path = `/branches/${encodeURIComponent(branchId)}/attachments/${encodeURIComponent(attachmentId)}/content`;
    return this.download(
      path + (params ? '?' + params : ''),
      async (response, contentType) => {
        if (download) {
          if (contentType !== 'application/octet-stream') throw responseError(415);
        } else if (
          contentType !== 'text/plain' &&
          contentType !== 'application/pdf' &&
          !isPreviewImageMime(contentType)
        )
          throw responseError(415);
        const blob = await response.blob();
        if (!blob.size) throw responseError(503);
        return { blob, contentType };
      },
      signal,
    );
  }
}
