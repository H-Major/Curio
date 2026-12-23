import { useAuthStore } from '@/stores/auth';

export interface VersionRange {
  current_version?: string | null;
  min_version?: string | null;
  max_version?: string | null;
}
export interface AcceptanceComponent extends VersionRange {
  id: string;
  label: string;
}
export interface ComponentUpdate {
  local_version: string | null;
  latest_version: string | null;
  update_available: boolean | null;
  errors: string[];
}
export interface Qualification extends VersionRange {
  components?: AcceptanceComponent[];
  repository_sync?: boolean;
  reason: string;
  sources: string[];
  job_id: string | null;
  active_job_ids?: string[];
  execution_id: string | null;
  resume_required: boolean;
}
export interface Item {
  candidate_id: string | null;
  candidates: {
    download?: boolean;
    cli_version: string;
    components: { name?: string; label?: string; version: string | null; download?: boolean }[];
  }[];
  id: string;
  harness_id: string;
  stage: string;
  reason: string | null;
  progress: { completed: number; total: number; downloaded?: number | null };
  report_id: string | null;
  actions: string[];
}
export interface Job {
  created_at: number;
  id: string;
  revision: number;
  state: string;
  items: Item[];
}
export interface Combo {
  harness_id: string;
  layout?: string;
  machine: string;
  arch: string;
  cli_version: string;
  components: { name: string; version: string | null; sha256: string }[];
}
export interface Report {
  execution_id: string;
  repository_status?: 'included' | 'syncing' | 'published' | 'blocked' | 'failed' | null;
  downloaded?: string[];
  labels?: Record<string, string>;
  origin_match?: boolean;
  id: string;
  combo: Combo;
  actions: string[];
  host_match: boolean;
  reason: string | null;
  checks: { id: string; duration_ms: number; state: string }[];
}
export interface Preview {
  deploy?: boolean;
  id: string;
  digest: string;
  base_revision: number;
  action: string;
  expires_at: number;
  changes: {
    replace?: string[];
    labels?: Record<string, string>;
    combo: Combo;
    sources: string[];
  }[];
  impact: { active: boolean; busy_harnesses: number; tasks: number; resume_required: boolean };
  outbound: object[];
  recipient: string | null;
}
export interface Publication {
  reason?: string | null;
  deploy?: boolean;
  local?: boolean;
  id: string;
  scope: string;
  action: string;
  state: string;
  revision: number | null;
  items: { harness_id: string; state: string }[];
}
export interface Environment {
  operation_id?: string;
  state: string;
  machine: string | null;
  arch: string;
  missing: string[];
}
const root = '/admin/harness-qualifications';

export function useAcceptance() {
  const { client } = useAuthStore();
  function get<T>(path: string) {
    return client.managementRequest<T>('harness.manage', root + path);
  }
  async function post<T>(path: string, data: object, status = 202, revision?: number) {
    const request_id = crypto.randomUUID();
    try {
      return await client.managementRequest<T>('harness.manage', root + path, {
        method: 'POST',
        status,
        revision,
        body: { ...data, request_id },
      });
    } catch (error) {
      if (
        error &&
        typeof error === 'object' &&
        'status' in error &&
        Number(error.status) > 0 &&
        Number(error.status) < 500
      )
        throw error;
      const record = await get<{ kind: string; id: string }>('/requests/' + request_id).catch(
        () => null,
      );
      if (record && ['jobs', 'previews', 'publications'].includes(record.kind))
        return get<T>('/' + record.kind + '/' + record.id);
      throw error;
    }
  }
  return { get, post };
}
