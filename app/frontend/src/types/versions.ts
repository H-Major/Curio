export type Program = 'codex' | 'opencode' | 'antigravity' | 'dsh';
export type Part = 'cli' | 'adapter' | 'opencode' | 'antigravity' | 'dsh';
export type Versions = Partial<Record<Part, string>>;
export type DownloadSource = 'auto' | 'domestic_first' | 'official';

export interface Installation {
  task_id: string | null;
  target: Part;
  operation: 'install' | 'update' | 'rollback';
  attempts: { versions: Versions; total: number; error: string | null }[];
  attempt: number;
  reason: string | null;
  stage:
    | 'idle'
    | 'preparing'
    | 'downloading'
    | 'verifying'
    | 'installing'
    | 'checking'
    | 'waiting_idle'
    | 'switching'
    | 'completed'
    | 'failed'
    | 'cancelled';
  source: 'cache' | 'official' | 'domestic' | null;
  downloaded: number;
  total: number | null;
  cancellable: boolean;
  restarted: boolean;
  detail: 'switching' | 'repacking' | 'reconnecting' | 'discarded' | null;
  error: string | null;
}

export interface VersionAction {
  action_id: string;
  versions: Versions;
  download_size: number;
  reversible: boolean;
}

export interface VersionSnapshot {
  current: Partial<
    Record<
      Part,
      {
        version: string;
        source: string;
        managed: boolean;
        revoked: string | null;
      }
    >
  >;
  recommended: Versions;
  previous: Versions;
  fallback_count: number;
  download_size: number;
  download_source: DownloadSource;
  mirror: boolean;
  last_success: number | null;
  check_error: string | null;
  unavailable: string | null;
  update: VersionAction | null;
  update_error: string | null;
  rollback: VersionAction | null;
  rollback_error: string | null;
  installation: Installation;
}

export type VersionCommand =
  | { action: 'status' }
  | { action: 'check'; data: { trigger: 'open' | 'manual' } }
  | { action: 'update' | 'rollback'; data: { action_id: string } };
