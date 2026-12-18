import type { DownloadSource, Installation } from './versions';
import type { ApiErrorCode, QuotaUsage } from './api';

export type OpenCodeSource = 'go' | 'zen' | 'free' | 'provider' | 'custom';
export type OpenCodeKind = 'free' | 'console' | 'provider' | 'custom';

export interface LocalOpenCodeProvider {
  id: string;
  provider: string;
  name: string;
  kind: Exclude<OpenCodeKind, 'free'>;
  method: 'key' | 'oauth' | 'anonymous' | 'unsupported';
  destination: string | null;
  models: number;
  account: number;
  active: boolean;
  status: 'available' | 'configured' | 'unsupported';
}

export interface OpenCodeConnection {
  id: string;
  kind: OpenCodeKind;
  method: 'oauth' | 'key' | 'anonymous';
  provider: string;
  alias: string;
  base_url: string | null;
  model_id: string | null;
  enabled: boolean;
  lan_enabled: boolean;
  error: ApiErrorCode | null;
  checked_at: string | null;
  last_success: Record<string, string>;
  last_call_error: ApiErrorCode | null;
  go: 'present' | 'absent' | 'unknown';
  quota: QuotaUsage | null;
  budgets: {
    per_model?: boolean;
    resets_at?: number | null;
    limit: number;
    spent: number;
    shared: boolean;
    coverage: 'models' | 'all';
  }[];
  nodes: number;
}

export interface OpenCodeState {
  local: boolean;
  platform: string | null;
  program_source: 'path' | 'app' | 'manual' | 'desktop' | null;
  program_path: string | null;
  desktop_candidate: {
    candidate_id: string;
    source: 'desktop';
    version: string;
    path: string;
  } | null;
  enabled: boolean;
  version: string | null;
  install_version: string;
  installing: boolean;
  downloaded: number;
  download_size: number;
  download_source: DownloadSource | null;
  installation: Installation | null;
  path: string;
  error: ApiErrorCode | null;
  connections: OpenCodeConnection[];
  providers: Record<string, string>;
  login: {
    state: 'idle' | 'pending' | 'complete' | 'failed' | 'expired';
    url: string | null;
    code?: string | null;
  };
}

export interface OpenCodeConnect {
  kind: OpenCodeKind;
  provider?: string;
  alias?: string;
  base_url?: string;
  model_id?: string;
  replace_id?: string;
  key?: string;
}

export type OpenCodeCommand =
  | { action: 'status' | 'check' | 'install' | 'cancel' }
  | { action: 'install/cancel'; data: { task_id: string } }
  | { action: 'download-source'; data: { download_source: DownloadSource } }
  | { action: 'program'; data: { enabled?: boolean; path?: string; candidate_id?: string } }
  | { action: 'connect'; data: OpenCodeConnect }
  | { action: 'import'; id: string }
  | { action: 'efforts'; id: string; model: string; efforts: string[] | null }
  | { action: 'login'; data: { kind: 'console'; replace_id?: string; alias?: string } }
  | { action: 'share' | 'activate'; id: string; enabled: boolean }
  | { action: 'disconnect'; id: string };
