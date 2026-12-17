import type { DownloadSource, Installation } from './versions';
export type { DownloadSource } from './versions';
export type CodexTarget = 'cli' | 'adapter';
type ProgramOrigin = 'path' | 'manual' | 'app' | 'desktop' | 'legacy' | 'experiment';

export interface CodexComponent {
  status: 'ready' | 'missing' | 'incompatible' | 'restricted' | 'changed' | 'timeout';
  source: ProgramOrigin | null;
  path: string | null;
  version: string | null;
  error: string | null;
  manual_path: string;
  pending_path: string;
}

export type CodexInstallation = Installation;

export interface CodexState {
  platform: string;
  mode: 'manual' | 'auto';
  program: CodexComponent;
  adapter: CodexComponent;
  candidates: { candidate_id: string; path: string; source: ProgramOrigin; version: string }[];
  download_source: DownloadSource;
  installable: boolean;
  cli_version: string;
  cli_size: number | null;
  adapter_size: number;
  installation: CodexInstallation;
}

export type CodexCommand =
  | { action: 'status' }
  | { action: 'program'; data: { codex_path: string } | { acp_adapter_path: string } }
  | { action: 'select'; data: { candidate_id: string } }
  | { action: 'download-source'; data: { download_source: DownloadSource } }
  | { action: 'install'; data: { target: CodexTarget } }
  | { action: 'install/cancel'; data: { task_id: string } };
