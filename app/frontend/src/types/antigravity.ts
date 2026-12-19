import type { ModelCapability } from './api';
import type { DownloadSource, VersionSnapshot } from './versions';

export interface AntigravityCandidate {
  candidate_id: string;
  version: string;
  source: 'app' | 'path' | 'manual';
  path: string;
}
export interface AntigravityConnection {
  id: string;
  alias: string;
  method: 'host' | 'private' | 'gemini_key';
  enabled: boolean;
  count: number;
  verified: boolean;
  error: string | null;
}
export interface AntigravityState {
  platform: string;
  reader_ready: boolean;
  private_login: boolean;
  candidates: AntigravityCandidate[];
  program: AntigravityCandidate | null;
  error: string | null;
  lan_enabled: boolean;
  lan_paused: boolean;
  paused_models: ModelCapability[] | null;
  connections: AntigravityConnection[];
  versions: VersionSnapshot;
  login: {
    state: 'pending' | 'idle' | 'expired';
    login_id: string | null;
    url: string | null;
  };
}
export type GooglePreview = { token: string; account: string };
export type AntigravityTest = { model: string; search: boolean; read: boolean; confirmed: true };
type Add = { alias: string; replace_id?: string };

export type AntigravityCommand =
  | { action: 'status' | 'check' | 'install' | 'cancel' }
  | { action: 'program'; data: { candidate_id: string } | { path: string } }
  | { action: 'install/cancel'; data: { task_id: string } }
  | { action: 'download-source'; data: { download_source: DownloadSource } }
  | { action: 'login/reuse'; data: Add & { token: string } }
  | { action: 'login/start'; data: Add }
  | { action: 'login/complete'; data: { login_id: string; code: string } }
  | { action: 'connections'; data: Add & { key: string } }
  | { action: 'edit'; id: string; data: { alias: string } | { enabled: boolean } }
  | { action: 'disconnect'; id: string };
