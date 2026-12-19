import type { ModelCapability } from './api';
import type { DownloadSource, VersionSnapshot } from './versions';

export type Protocol = 'openai_chat' | 'anthropic_messages';
export type DshKind = 'api_key' | 'account' | 'custom';
export interface DshModel {
  id: string;
  label?: string | null;
  context_window?: number | null;
  efforts?: string[];
}
export interface DshRoute {
  kind: DshKind;
  protocol?: Protocol | null;
  base_url?: string | null;
  models: DshModel[];
  masked_identity?: string | null;
}
export interface DshCandidate {
  candidate_id: string;
  version: string;
  path: string;
  source: 'desktop' | 'cli' | 'managed';
}
export interface DshConnection extends DshRoute {
  id: string;
  alias: string;
  origin: 'host' | 'app';
  enabled: boolean;
  auth_status: string;
  verified: boolean;
  count: number;
  error: string | null;
  balance: { amount: string; currency: string } | null;
}
export interface DshImport extends DshRoute {
  candidate_id: string | null;
  profile: string;
  expires_at: number;
  existing_id: string | null;
  unavailable_reason: string | null;
}
export interface DshState {
  platform: string;
  reader_ready: boolean;
  private_login: boolean;
  program: DshCandidate | null;
  candidates: DshCandidate[];
  connections: DshConnection[];
  versions: VersionSnapshot;
  error: string | null;
  lan_enabled: boolean;
  lan_paused: boolean;
  paused_models: ModelCapability[] | null;
  login: {
    state: 'pending' | 'ready' | 'failed' | 'expired' | 'idle';
    login_id: string | null;
    url: string | null;
    masked_identity: string | null;
  };
}
type Add = { alias: string; replace_id?: string };
export type DshCommand =
  | { action: 'status' | 'install' | 'check' }
  | { action: 'program'; data: { candidate_id: string } | { path: string } }
  | { action: 'download-source'; data: { download_source: DownloadSource } }
  | { action: 'install/cancel'; data: { task_id: string } }
  | { action: 'login/start'; data: Add }
  | { action: 'login/complete' | 'cancel'; data: { login_id: string } }
  | { action: 'imports/confirm'; data: Add & { candidate_id: string } }
  | {
      action: 'connections';
      data: Add &
        (
          | { kind: 'api_key'; key: string }
          | {
              kind: 'custom';
              protocol: Protocol;
              base_url: string;
              models: DshModel[];
              key?: string;
            }
        );
    }
  | { action: 'edit'; id: string; data: { enabled?: boolean; alias?: string; models?: DshModel[] } }
  | { action: 'disconnect'; id: string };
export type DshVerify = { model: string; read: boolean; search: boolean; confirmed: true };
