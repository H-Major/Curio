import type { ConnectionModel, PersonalConnection } from '@/types/api';

export type Adapter = 'codex' | 'opencode' | 'antigravity' | 'dsh';
export function isAdapter(id: string): id is Adapter {
  return ['codex', 'opencode', 'antigravity', 'dsh'].includes(id);
}

export type NewConnection =
  | { kind: 'login' | 'free' }
  | { kind: 'console' | 'api_key' | 'gemini_key'; key: string }
  | { kind: 'provider'; provider: string; key: string }
  | {
      kind: 'custom';
      endpoint_id: string;
      protocol: NonNullable<PersonalConnection['protocol']>;
      models: ConnectionModel[];
      key?: string;
    };

const officialLogin: Record<Adapter, string> = {
  codex: 'https://auth.openai.com/codex/device',
  opencode: 'https://opencode.ai/authorize',
  antigravity: 'https://accounts.google.com/o/oauth2/auth',
  dsh: 'https://platform.deepseek.com/dsh/authorize',
};

export function officialURL(harness: Adapter, raw: string | null): string | null {
  if (!raw || raw.length > 8192 || !/^[!-~]+$/.test(raw) || /[#\\]/.test(raw)) return null;
  const base = officialLogin[harness];
  if (harness === 'codex') return raw === base ? raw : null;
  if (raw !== base && !raw.startsWith(base + '?')) return null;
  const query = new URL(raw).searchParams;
  const keys = new Set<string>();
  for (const key of query.keys()) {
    const name = key.toLowerCase();
    if (
      keys.has(name) ||
      keys.size >= 48 ||
      /^(access_token|refresh_token|token|id_token|code|api_key|client_secret|code_verifier)$/.test(
        name,
      )
    )
      return null;
    keys.add(name);
  }
  if (
    harness === 'antigravity' &&
    (query.get('code_challenge_method') !== 'S256' ||
      !/^[a-zA-Z0-9_-]{43}$/.test(query.get('code_challenge') ?? '') ||
      !query.get('state') ||
      query.get('redirect_uri') !== 'https://antigravity.google/oauth-callback')
  )
    return null;
  return raw;
}

export function matchesCallback(start: string | null, raw: string) {
  if (
    !start ||
    !officialURL('antigravity', start) ||
    !raw.startsWith('https://antigravity.google/oauth-callback?') ||
    raw.length > 8192 ||
    !/^[!-~]+$/.test(raw) ||
    /[#\\]/.test(raw)
  )
    return false;
  const query = new URL(raw).searchParams;
  const state = new URL(start).searchParams.get('state');
  return (
    query.getAll('state').length === 1 &&
    query.get('state') === state &&
    query.getAll('code').length === 1 &&
    !!query.get('code') &&
    !query.has('error')
  );
}
