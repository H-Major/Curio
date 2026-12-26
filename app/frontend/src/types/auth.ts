export interface SessionContext {
  entry: 'local' | 'public';
  user_access_enabled: boolean;
  csrf_token: string;
  setup_required?: boolean;
}

export interface Authenticated extends SessionContext {
  state: 'authenticated';
  user: { id: string; email: string; role: 'admin' | 'user' | 'demo' };
  session: {
    id: string;
    remember: boolean;
    access_expires_at: string;
    idle_expires_at: string;
    absolute_expires_at: string;
    reauth_until: string;
  };
  permissions: Permission[];
}

export type SessionView =
  | (SessionContext & { state: 'anonymous' })
  | (SessionContext & { state: 'refresh_required'; session: { id: string } })
  | Authenticated;

export type Permission =
  | 'workspace'
  | 'demo.manage'
  | 'demo.preview'
  | 'users.manage'
  | 'policy.manage'
  | 'harness.manage'
  | 'audit.read'
  | 'host.manage';

export interface NewPassword {
  password: string;
  password_confirm: string;
}

export interface LoginRequest {
  email: string;
  password: string;
  remember: boolean;
}

export type SetupRequest = NewPassword & { email: string; setup_code: string };
export type RegisterRequest = NewPassword & { email: string; invite_code: string };
export type RecoverRequest = NewPassword & { email: string; recovery_code: string };
export type PasswordRequest = NewPassword & { current_password?: string };
export interface AccountResult {
  state: 'active' | 'provisioning';
}

export interface DeviceSession {
  id: string;
  device: string;
  current: boolean;
  entry: SessionContext['entry'];
  created_at: string;
  last_active_at: string;
  absolute_expires_at: string;
}

export interface ListOptions {
  cursor?: string | null;
  limit?: number;
}

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}

export interface UserRecord {
  id: string;
  email: string;
  role: 'admin' | 'user';
  state: 'provisioning' | 'active' | 'disabled' | 'pending_delete' | 'purging';
  revision: number;
  created_at: string;
  delete_after: string | null;
  recovery: { id: string; expires_at: string } | null;
}

export type UserAction = 'disable' | 'enable' | 'undo-delete';
export interface RecoveryCode {
  id: string;
  expires_at: string;
  revision: number;
  code: string;
}

export interface Invitation {
  id: string;
  state: 'unused' | 'used' | 'expired' | 'revoked';
  created_at: string;
  expires_at: string;
  used_at: string | null;
  revoked_at: string | null;
}

export type IssuedInvitation = Invitation & { code: string };
export interface Policy {
  demo_enabled?: boolean;
  revision: number;
  user_access_enabled: boolean;
  sandbox_mode: 'auto' | 'off';
  ever_multi_user: boolean;
  harnesses: { harness_id: string; enabled: boolean }[];
}

export type PolicyChange =
  | { user_access_enabled: boolean; sandbox_mode?: never }
  | { sandbox_mode: Policy['sandbox_mode']; user_access_enabled?: never };

export interface AuditRecord {
  id: string;
  created_at: string;
  event: string;
  result: string;
  actor_id: string | null;
  target_id: string | null;
  request_id: string;
}

export interface Network {
  revision: number;
  public_access_enabled: boolean;
}

export type NativeMode = { enabled: boolean; revision: number };
export type NativeListing = {
  program_changed: boolean;
  items: { id: string; origin?: string; alias: string; models: number; state: string }[];
  unsupported: number;
  components: string[];
  approval: string | null;
};

export interface LocalConnection {
  candidate_id: string;
  name: string;
  method: 'api_key' | 'oauth';
  base_url: string | null;
  models: number;
  replace_id: string | null;
}

export interface LocalConnections {
  revision: number;
  items: LocalConnection[];
}

export interface EndpointRequest {
  harness_id: string;
  base_url: string;
}

export type Endpoint = EndpointRequest & { id: string };

export interface Endpoints {
  revision: number;
  items: Endpoint[];
}

export interface DemoPolicy {
  revision: number;
  enabled: boolean;
  state: 'off' | 'preparing' | 'ready' | 'failed';
  link_issued: boolean;
  can_copy: boolean;
  sandbox_mode: Policy['sandbox_mode'];
  harnesses: {
    harness_id: string;
    display_name: string;
    enabled: boolean;
    selected_count: number;
    available_count: number | null;
    catalog_state: string;
  }[];
}
export interface DemoOption {
  option_id: string;
  model_label: string;
  connection_label: string;
  provider: string | null;
  selected: boolean;
  available: boolean;
  reason: string | null;
  source_tags: ('local' | 'intranet' | 'http')[] | null;
}
export interface DemoOptions {
  revision: number;
  items: DemoOption[];
  catalog: { revision: string; next_cursor: string | null; complete: boolean };
}
