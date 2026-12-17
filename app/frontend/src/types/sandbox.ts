export interface SandboxPreferences {
  mode: 'auto' | 'off';
  download_source: 'domestic_first' | 'official';
}

export interface SandboxHarness {
  harness_id: string;
  protection: 'system' | 'native';
  next_run: 'sandbox' | 'direct' | 'blocked' | 'native';
  sandbox_tasks: number;
  direct_tasks: number;
  sandbox_processes: number;
  direct_processes: number;
  lan_paused: boolean;
  reason: string | null;
}

export interface SandboxState extends SandboxPreferences {
  platform: 'linux' | 'wsl2' | 'windows' | 'macos' | 'other';
  component: {
    name: 'Bubblewrap' | 'AppContainer' | 'App Sandbox' | 'unknown';
    status: 'checking' | 'ready' | 'missing' | 'incompatible' | 'restricted' | 'error';
    installable: boolean;
    reason: string | null;
  };
  harnesses: SandboxHarness[];
  reader_ready: boolean;
  installation: {
    stage:
      | 'idle'
      | 'downloading'
      | 'verifying'
      | 'authorizing'
      | 'installing'
      | 'checking'
      | 'completed'
      | 'failed'
      | 'cancelled';
    cancellable: boolean;
    downloaded: number;
    total: number | null;
    source: 'cache' | 'domestic' | 'official' | 'system' | 'bundled' | null;
    error: string | null;
  };
}

export type SandboxCommand =
  | { action: 'status' | 'check' | 'install' | 'install/cancel' }
  | { action: 'save'; data: Partial<SandboxPreferences> };
