import type { AntigravityCommand, AntigravityState, AntigravityTest, GooglePreview } from '@/types/antigravity';
import type { DshCommand,DshState,DshImport,DshVerify } from '@/types/dsh';
import type { Program, VersionCommand, VersionSnapshot } from '@/types/versions';
import type { LocalOpenCodeProvider, OpenCodeCommand, OpenCodeState } from '@/types/opencode';
import type { CodexCommand, CodexState } from '@/types/codex';
import type { SandboxCommand, SandboxState } from '@/types/sandbox';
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
  AccountSettings,
  PersonalPatch,
} from '@/types/api';
import axios, { type AxiosInstance, type AxiosResponse } from 'axios';
import { projectBranchPreview } from '@/lib/branchPreview';
import { reloadLibrary } from '@/lib/workspaceAccess';
import { ApiError, responseError } from './errors';
import { apiReferrerPolicy, rejection, type IdentityClient } from './auth';
import type {
  ApprovalReplyRequest,
  ApprovalReplyResponse,
  AsyncRequestStatus,
  AttachmentContextQuery,
  BackupRecord,
  BranchAttachmentsResponse,
  BranchActivityResponse,
  BranchRead,
  BranchSyncResponse,
  BranchDetail,
  BranchPreview,
  CancelRunRequest,
  CapabilitiesResponse,
  CreateChildBranchAccepted,
  CreateChildBranchRequest,
  ChildDraftSummary,
  CreateDraftRequest,
  DraftRecord,
  GlobalSettings,
  PatchDraftRequest,
  PatchGlobalSettingsRequest,
  RegenerateAccepted,
  RegenerateMessageRequest,
  RenameBranchResponse,
  RenameRequest,
  ReserveUploadRequest,
  RestoreBackupRequest,
  RestoreBackupResponse,
  RetryRunAccepted,
  RunSnapshot,
  SubmitQuestionAccepted,
  SubmitQuestionRequest,
  TreeDetail,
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

export interface PublicDomainUpdate {
  previous: string[];
  domains: string[];
}

export interface CurioApiClient {
  getPersonalSettings?(): Promise<AccountSettings>;
  patchPersonalSettings?(req: PersonalPatch, revision: number): Promise<AccountSettings>;
  getAccountCapabilities?(): Promise<AccountCapabilities>;
  versions(harness: Program, command: VersionCommand): Promise<VersionSnapshot>;
  dsh(command:DshCommand):Promise<DshState>;
  dshImports():Promise<{items:DshImport[]}>;
  verifyDsh(data:DshVerify):Promise<{text:boolean;read:boolean;search:boolean;read_search:boolean}>;
  antigravity(command: AntigravityCommand): Promise<AntigravityState>;
  previewGoogle(): Promise<{ candidate: GooglePreview | null }>;
  verifyAntigravity(data: AntigravityTest): Promise<{ read: boolean; search: boolean }>;
  codex(command: CodexCommand): Promise<CodexState>;
  sandbox(command: SandboxCommand): Promise<SandboxState>;
  localOpenCodeProviders(): Promise<LocalOpenCodeProvider[]>;
  opencode(command: OpenCodeCommand): Promise<OpenCodeState>;
  codexLogin(action: 'start' | 'status' | 'cancel'): Promise<LoginStatus>;
  reuseHostLogin(): Promise<CapabilitiesResponse>;
  setLibrary(id: string): void;
  listProjects(state?: 'active' | 'archived'): Promise<Directory>;
  listTrees(projectId: string): Promise<TreeList>;
  legacyTitles(id: string): Promise<LegacyTitles>;
  impact(kind: ImpactKind, id: string): Promise<Impact>;
  catalog(action: CatalogCommand, conditions: CatalogConditions): Promise<CatalogResult>;
  exportProject(id: string): Promise<ProjectExport>;
  getTree(treeId: string): Promise<TreeDetail>;

  renameBranch(branchId: string, req: RenameRequest): Promise<RenameBranchResponse>;
  deleteBranch(branchId: string, revision: number): Promise<void>;
  savePreference(
    id: string,
    req: import('@/types/api').NodePreference,
  ): Promise<import('@/types/api').NodePreference>;
  cancelPreparation(id: string): Promise<AsyncRequestStatus>;
  getBranch(branchId: string): Promise<BranchDetail>;
  syncBranch(branchId: string, read: BranchRead, base?: string): Promise<BranchSyncResponse>;
  getBranchActivity(branchId: string): Promise<BranchActivityResponse>;
  getBranchPreview(branchId: string, allowLegacy?: boolean): Promise<BranchPreview>;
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

  publicDomains(update?: PublicDomainUpdate): Promise<{ domains: string[] }>;
  getSettings(): Promise<GlobalSettings>;
  patchSettings(req: PatchGlobalSettingsRequest): Promise<GlobalSettings>;
  getCapabilities(): Promise<CapabilitiesResponse>;
  logoutCodex(): Promise<CapabilitiesResponse>;
  checkConnection(): Promise<CapabilitiesResponse>;
  getBranchUsage(branchId: string): Promise<UsageSnapshot>;

  listBackups(): Promise<BackupRecord[]>;
  createBackup(): Promise<BackupRecord>;
  restoreBackup(backupId: string, req: RestoreBackupRequest): Promise<RestoreBackupResponse>;

  // 文件处理：草稿、三阶段分文件上传、授权清单与受控原件（接口设计 §6）
  listChildDrafts(treeId: string): Promise<ChildDraftSummary[]>;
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

function requestError(err: unknown) {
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

export class RealHttpClient implements CurioApiClient {
  private readonly http: AxiosInstance;
  private readonly lifetime = new AbortController();

  constructor(
    private readonly baseURL = '/api/v1',
    private readonly identity?: IdentityClient,
  ) {
    if (baseURL !== '/api/v1') throw new TypeError('无效服务入口');
    identity?.signal.addEventListener('abort', () => this.close(), { once: true });
    this.http = axios.create({
      baseURL,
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
          /^\/(?:connection|security)\//.test(path) || path === '/settings/public-domains';
        const send = axios.getAdapter('fetch');
        return this.run(
          method,
          !personal && (method !== 'GET' || path.endsWith('/sync')),
          async (headers, signal) => {
            const previous = config.headers.get('X-Library-Id');
            if (previous && previous !== this.library) aborted();
            const outgoing = new axios.AxiosHeaders(config.headers);
            outgoing.delete(['X-Curio-Activity', 'X-CSRF-Token', 'X-Session-Id']);
            if (personal) outgoing.delete('X-Library-Id');
            headers.forEach((value, key) => {
              if (!personal || key !== 'x-library-id') outgoing.set(key, value);
            });
            const response = await send({
              ...config,
              fetchOptions: { ...config.fetchOptions, referrerPolicy: apiReferrerPolicy(method) },
              headers: outgoing,
              signal,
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
      });
      if (signal.aborted || (library && library !== this.library)) aborted();
      return result;
    } catch (error) {
      if (error instanceof ApiError && error.code === 'LIBRARY_CHANGED') reloadLibrary();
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

  private library = '';
  get libraryId() {
    return this.library;
  }
  setLibrary(id: string) {
    if (this.lifetime.signal.aborted) return;
    if (this.library && this.library !== id) return reloadLibrary();
    this.library = id;
    this.http.defaults.headers.common['X-Library-Id'] = id;
  }

  listProjects(state: 'active' | 'archived' = 'active'): Promise<Directory> {
    return this.requestWithResponse<Directory>(() =>
      this.http.get('/projects', { params: { state } }),
    ).then(({ data, headers }) => ({
      ...data,
      branchSync: state === 'active' && headers['x-curio-branch-sync'] === '1',
    }));
  }
  listTrees(projectId: string): Promise<TreeList> {
    return this.request(() => this.http.get('/trees', { params: { project_id: projectId } }));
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
      this.request<CatalogResult>(() => this.http.request({ method, url, data, headers }));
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
      case 'create_project':
        return send('post', '/projects', { title: action.title });
      case 'rename_project':
        return send('patch', '/projects/' + id, { title: action.title });
      case 'project_order':
        return send('put', '/projects/order', { project_ids: action.ids });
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

  syncBranch(branchId: string, read: BranchRead, base?: string): Promise<BranchSyncResponse> {
    return this.request(() =>
      this.http.get(`/branches/${encodeURIComponent(branchId)}/sync`, {
        params: read,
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

  publicDomains(update?: PublicDomainUpdate): Promise<{ domains: string[] }> {
    const path = '/settings/public-domains';
    return this.request(() => (update ? this.http.put(path, update) : this.http.get(path)));
  }

  getSettings(): Promise<GlobalSettings> {
    return this.request(() => this.http.get('/settings'));
  }

  getPersonalSettings(): Promise<AccountSettings> {
    return this.request(() => this.http.get('/settings'));
  }

  patchPersonalSettings(req: PersonalPatch, revision: number): Promise<AccountSettings> {
    return this.request(() => this.http.patch('/settings', req, {
      headers: { 'If-Match': '"' + revision + '"' },
    }));
  }

  getAccountCapabilities(): Promise<AccountCapabilities> {
    return this.request(() => this.http.get('/capabilities'));
  }

  patchSettings(req: PatchGlobalSettingsRequest): Promise<GlobalSettings> {
    return this.request(() => this.http.patch('/settings', req));
  }

  localOpenCodeProviders(): Promise<LocalOpenCodeProvider[]> {
    return this.request(() => this.http.post('/connection/opencode/local-providers', {}));
  }

  versions(harness: Program, cmd: VersionCommand): Promise<VersionSnapshot> {
    const base = '/connection/' + harness + '/versions';
    if (cmd.action === 'status') return this.request(() => this.http.get(base));
    return this.request(() => this.http.post(base + '/' + cmd.action, cmd.data, { timeout: 20_000 }));
  }

  dsh(cmd:DshCommand):Promise<DshState> {
    const base='/connection/dsh'
    const options={timeout:180000}
    if(cmd.action==='status') return this.request(()=>this.http.get(base,options))
    if(cmd.action==='cancel') return this.request(()=>this.http.delete(base+'/login',{...options,data:cmd.data}))
    if(cmd.action==='edit'||cmd.action==='disconnect'){
      const path=base+'/connections/'+encodeURIComponent(cmd.id)
      if(cmd.action==='disconnect')return this.request(()=>this.http.delete(path,options))
      return this.request(()=>this.http.patch(path,cmd.data,options))
    }
    const path=base+'/'+cmd.action
    if(cmd.action==='program'||cmd.action==='download-source')return this.request(()=>this.http.patch(path,cmd.data,options))
    return this.request(()=>this.http.post(path,'data' in cmd?cmd.data:{},options))
  }
  dshImports():Promise<{items:DshImport[]}> {
    return this.request(()=>this.http.post('/connection/dsh/imports/preview',{},{timeout:60000}))
  }
  verifyDsh(data:DshVerify):Promise<{text:boolean;read:boolean;search:boolean;read_search:boolean}> {
    return this.request(()=>this.http.post('/connection/dsh/models/verify',data,{timeout:190000}))
  }
  antigravity(cmd: AntigravityCommand): Promise<AntigravityState> {
    const base = '/connection/antigravity';
    const options = { timeout: 180_000 };
    if (cmd.action === 'status') return this.request(() => this.http.get(base, options));
    if (cmd.action === 'cancel') return this.request(() => this.http.delete(base + '/login', options));
    if (cmd.action === 'edit' || cmd.action === 'disconnect') {
      const url = base + '/connections/' + encodeURIComponent(cmd.id);
      if (cmd.action === 'disconnect') return this.request(() => this.http.delete(url, options));
      return this.request(() => this.http.patch(url, cmd.data, options));
    }
    const url = base + '/' + cmd.action;
    if (cmd.action === 'program' || cmd.action === 'download-source') {
      return this.request(() => this.http.patch(url, cmd.data, options));
    }
    return this.request(() => this.http.post(url, 'data' in cmd ? cmd.data : {}, options));
  }

  previewGoogle(): Promise<{ candidate: GooglePreview | null }> {
    return this.request(() => this.http.post('/connection/antigravity/login/preview', {}, { timeout: 45_000 }));
  }

  verifyAntigravity(data: AntigravityTest): Promise<{ read: boolean; search: boolean }> {
    return this.request(() => this.http.post('/connection/antigravity/models/verify', data, { timeout: 190_000 }));
  }

  codex(cmd: CodexCommand): Promise<CodexState> {
    const base = '/connection/codex';
    if (cmd.action === 'status') return this.request(() => this.http.get(base));
    const url = base + '/' + cmd.action;
    const options = { timeout: 120_000 };
    if (cmd.action === 'program' || cmd.action === 'download-source') {
      return this.request(() => this.http.patch(url, cmd.data, options));
    }
    return this.request(() => this.http.post(url, cmd.data, options));
  }

  sandbox(cmd: SandboxCommand): Promise<SandboxState> {
    const base = '/security/sandbox';
    if (cmd.action === 'status') return this.request(() => this.http.get(base));
    // Switching back to automatic can run the same OS checks as a manual probe.
    const options = { timeout: 120_000 };
    if (cmd.action === 'save') return this.request(() => this.http.patch(base, cmd.data, options));
    return this.request(() => this.http.post(base + '/' + cmd.action, {}, options));
  }

  opencode(cmd: OpenCodeCommand): Promise<OpenCodeState> {
    const base = '/connection/opencode';
    const timeout = 120_000;
    switch (cmd.action) {
      case 'status':
        return this.request(() => this.http.get(base, { timeout }));
      case 'check':
      case 'install':
        return this.request(() => this.http.post(base + '/' + cmd.action, {}, { timeout }));
      case 'install/cancel':
        return this.request(() => this.http.post(base + '/install/cancel', cmd.data, { timeout }));
      case 'download-source':
      case 'program':
        return this.request(() => this.http.patch(base + '/' + cmd.action, cmd.data, { timeout }));
      case 'import':
        return this.request(() => this.http.post(base + '/import', { id: cmd.id }, { timeout }));
      case 'efforts':
        return this.request(() => this.http.patch(
          base + '/connections/' + encodeURIComponent(cmd.id) + '/efforts',
          { model: cmd.model, efforts: cmd.efforts },
          { timeout },
        ));
      case 'login':
      case 'connect':
        return this.request(() => this.http.post(base + '/' + cmd.action, cmd.data, { timeout }));
      case 'cancel':
        return this.request(() => this.http.delete(base + '/login', { timeout }));
      case 'activate':
        return this.request(() => this.http.patch(
          base + '/connections/' + encodeURIComponent(cmd.id) + '/activation',
          { enabled: cmd.enabled },
          { timeout },
        ));
      case 'share':
        return this.request(() =>
          this.http.patch(base + '/connections/' + encodeURIComponent(cmd.id), { enabled: cmd.enabled }),
        );
      case 'disconnect':
        return this.request(() =>
          this.http.delete(base + '/connections/' + encodeURIComponent(cmd.id), { timeout }),
        );
    }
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
    return this.request(() => this.http.post('/connection/check', {}, { timeout: 120_000 }));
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
  ): Promise<AttachmentContentResult> {
    const params = new URLSearchParams(buildAttachmentQueryParams(query)).toString();
    const path = `/branches/${encodeURIComponent(branchId)}/attachments/${encodeURIComponent(attachmentId)}/content`;
    return this.download(
      path + (params ? '?' + params : ''),
      async (response, contentType) => {
        if (!/^(text\/plain|application\/pdf|image\/(png|jpeg|webp))$/.test(contentType))
          throw responseError(415);
        const blob = await response.blob();
        if (!blob.size) throw responseError(503);
        return { blob, contentType };
      },
      signal,
    );
  }
}
