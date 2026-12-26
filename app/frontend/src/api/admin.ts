import type {
  AuditRecord,
  DemoPolicy,
  DemoOptions,
  EndpointRequest,
  Endpoints,
  Invitation,
  IssuedInvitation,
  ListOptions,
  LocalConnections,
  NativeListing,
  NativeMode,
  Network,
  Page,
  Permission,
  Policy,
  PolicyChange,
  RecoveryCode,
  UserAction,
  UserRecord,
} from '@/types/auth';
import type { PublicDomainUpdate } from './http';

export interface ManagementCall {
  <T>(
    permission: Permission,
    path: string,
    options?: {
      method: 'POST' | 'PATCH' | 'PUT' | 'DELETE';
      library?: string;
      revision?: number;
      body?: object;
      status?: number;
    },
  ): Promise<T>;
}

// Escape a single segment, never allow dot-segment normalization to select another handler.
export function pathId(id: string) {
  if (!/^[a-zA-Z0-9_-]+$/.test(id)) throw new TypeError('标识无效');
  return id;
}

function query({ cursor, limit }: ListOptions = {}) {
  const params = new URLSearchParams();
  if (cursor) params.set('cursor', cursor);
  if (limit !== undefined) {
    if (!Number.isSafeInteger(limit) || limit < 1 || limit > 100)
      throw new RangeError('分页数量无效');
    params.set('limit', String(limit));
  }
  return params.size ? '?' + params.toString() : '';
}

export class ManagementClient {
  constructor(private readonly request: ManagementCall) {}

  demo() {
    return this.request<DemoPolicy>('demo.manage', '/admin/demo');
  }
  setDemo(revision: number, enabled: boolean) {
    return this.request<DemoPolicy>('demo.manage', '/admin/demo', {
      method: 'PATCH',
      revision,
      body: { enabled },
    });
  }
  rotateDemo(revision: number) {
    return this.request<DemoPolicy>('demo.manage', '/admin/demo/rotate', {
      method: 'POST',
      revision,
      body: {},
    });
  }
  demoLink(domain?: string) {
    return this.request<{ url: string; revision: number }>('demo.manage', '/admin/demo/link', {
      method: 'POST',
      body: { domain },
    });
  }
  demoGroup(revision: number, h: string, enabled: boolean) {
    return this.request<DemoPolicy>('demo.manage', '/admin/demo/harnesses/' + pathId(h), {
      method: 'PATCH',
      revision,
      body: { enabled },
    });
  }
  demoOptions(
    library: string,
    h: string,
    q: string,
    selected_only: boolean,
    cursor?: string | null,
  ) {
    return this.request<DemoOptions>(
      'demo.manage',
      '/admin/demo/harnesses/' + pathId(h) + '/models/query',
      { method: 'POST', library, body: { q, selected_only, cursor } },
    );
  }
  selectDemo(
    library: string,
    h: string,
    revision: number,
    option_id: string,
    selected: boolean,
    catalog_revision: string,
  ) {
    return this.request<DemoPolicy>(
      'demo.manage',
      '/admin/demo/harnesses/' + pathId(h) + '/models',
      { method: 'PATCH', library, revision, body: { option_id, selected, catalog_revision } },
    );
  }

  activationNotices() {
    return this.request<string[]>('harness.manage', '/admin/harnesses/activation-notices', {
      method: 'POST',
      body: {},
    });
  }

  nativeMode() {
    return this.request<NativeMode>('harness.manage', '/connection/native');
  }

  setNativeMode(enabled: boolean, revision: number) {
    return this.request<NativeMode>('harness.manage', '/connection/native', {
      method: 'PATCH',
      revision,
      body: { enabled },
    });
  }

  nativeRefresh(id: string, force = false, approve?: string, revision?: number, source?: {origin: string; enabled: boolean}) {
    return this.request<NativeListing>(
      'harness.manage',
      '/connection/' + pathId(id) + '/native/refresh',
      {
        method: 'POST',
        revision,
        body: { force, approve, ...source },
      },
    );
  }

  users(options?: ListOptions) {
    return this.request<Page<UserRecord>>('users.manage', '/admin/users' + query(options));
  }

  changeUser(id: string, revision: number, action: UserAction) {
    if (!['disable', 'enable', 'undo-delete'].includes(action)) throw new TypeError('操作无效');
    return this.request<UserRecord>('users.manage', '/admin/users/' + pathId(id) + '/' + action, {
      method: 'POST',
      revision,
      body: {},
    });
  }

  deleteUser(id: string, revision: number) {
    return this.request<UserRecord>('users.manage', '/admin/users/' + pathId(id), {
      method: 'DELETE',
      revision,
      status: 202,
    });
  }

  issueRecovery(id: string, revision: number) {
    return this.request<RecoveryCode>(
      'users.manage',
      '/admin/users/' + pathId(id) + '/recovery-codes',
      {
        method: 'POST',
        body: {},
        revision,
        status: 201,
      },
    );
  }

  revokeRecovery(id: string, revision: number, codeId: string) {
    return this.request<void>(
      'users.manage',
      '/admin/users/' + pathId(id) + '/recovery-codes/' + pathId(codeId),
      {
        method: 'DELETE',
        revision,
        status: 204,
      },
    );
  }

  invitations(options?: ListOptions) {
    return this.request<Page<Invitation>>('users.manage', '/admin/invitations' + query(options));
  }

  invite() {
    return this.request<IssuedInvitation>('users.manage', '/admin/invitations', {
      method: 'POST',
      body: {},
      status: 201,
    });
  }

  revokeInvitation(id: string) {
    return this.request<void>('users.manage', '/admin/invitations/' + pathId(id), {
      method: 'DELETE',
      status: 204,
    });
  }

  policy() {
    return this.request<Policy>('policy.manage', '/admin/policy');
  }

  updatePolicy(revision: number, change: PolicyChange) {
    if (Object.keys(change).length !== 1) throw new TypeError('一次只能更改一项策略');
    const body =
      change.sandbox_mode !== undefined
        ? { sandbox_mode: change.sandbox_mode }
        : { user_access_enabled: change.user_access_enabled };
    return this.request<Policy>('policy.manage', '/admin/policy', {
      method: 'PATCH',
      revision,
      body,
    });
  }

  setHarness(id: string, revision: number, enabled: boolean) {
    return this.request<Policy>('harness.manage', '/admin/harnesses/' + pathId(id), {
      method: 'PATCH',
      revision,
      body: { enabled },
    });
  }

  audit(options?: ListOptions) {
    return this.request<Page<AuditRecord>>('audit.read', '/admin/audit' + query(options));
  }

  network() {
    return this.request<Network>('host.manage', '/admin/network');
  }

  setNetwork(revision: number, enabled: boolean) {
    return this.request<Network>('host.manage', '/admin/network', {
      method: 'PATCH',
      revision,
      body: { public_access_enabled: enabled },
    });
  }

  domains(update?: PublicDomainUpdate) {
    return this.request<{ domains: string[] }>(
      'host.manage',
      '/settings/public-domains',
      update && { method: 'PUT', body: { previous: update.previous, domains: update.domains } },
    );
  }

  localConnections(harness: string) {
    return this.request<LocalConnections>(
      'host.manage',
      '/connection/' + pathId(harness) + '/local/preview',
      {
        method: 'POST',
        body: {},
      },
    );
  }

  localTarget(harness: string, revision: number, candidate_id: string) {
    return this.request<{ intranet_token: string | null }>(
      'host.manage',
      '/connection/' + pathId(harness) + '/local/target',
      { method: 'POST', revision, body: { candidate_id } },
    );
  }

  useLocalConnection(
    harness: string,
    revision: number,
    candidate_id: string,
    intranet_token?: string,
  ) {
    return this.request('host.manage', '/connection/' + pathId(harness) + '/local/confirm', {
      method: 'POST',
      revision,
      body: { candidate_id, intranet_token },
    });
  }

  endpoints() {
    return this.request<Endpoints>('host.manage', '/admin/endpoints');
  }

  approveEndpoint(revision: number, { harness_id, base_url }: EndpointRequest) {
    return this.request<Endpoints>('host.manage', '/admin/endpoints', {
      method: 'POST',
      revision,
      body: { harness_id, base_url },
      status: 201,
    });
  }

  revokeEndpoint(revision: number, id: string) {
    return this.request<Endpoints>('host.manage', '/admin/endpoints/' + pathId(id), {
      method: 'DELETE',
      revision,
    });
  }
}
