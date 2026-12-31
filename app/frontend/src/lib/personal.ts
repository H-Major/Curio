import type { HarnessFeatures, ConnectionModel, PersonalConnection } from '@/types/api';

// Generated from reviewed code. Never accept a login origin from the network.
import forms from './harnessIndex.json';
export type Adapter = keyof typeof forms;
export function isAdapter(id: string): id is Adapter {
  return Object.hasOwn(forms, id);
}
export function formFor(id: string) {
  return isAdapter(id) ? forms[id] : ({ flow: 'generic', dualProgram: false } as const);
}

export type NewConnection =
  | { kind: 'login'; prefer_browser?: boolean }
  | { kind: 'free' }
  | { kind: 'console' | 'api_key' | 'gemini_key'; key: string }
  | { kind: 'provider'; provider: string; key: string }
  | ({
      kind: 'custom';
      protocol: NonNullable<PersonalConnection['protocol']>;
      models: ConnectionModel[];
      key?: string;
    } & ({ base_url: string } | { endpoint_id: string }));

export function supportsMethod(features: HarnessFeatures, kind: NewConnection['kind']) {
  const m = features.methods;
  switch (kind) {
    case 'login':
      return m.includes('login') || m.includes('console');
    case 'gemini_key':
      return m.includes('api_key');
    case 'custom':
      return features.custom_endpoint && m.includes(kind);
    case 'provider':
      return m.includes('provider_key');
    default:
      return m.includes(kind);
  }
}

export function browserLogin(harness: string) {
  if (!isAdapter(harness)) return;
  const form = forms[harness];
  return 'browser' in form ? form.browser : undefined;
}

export function callbackForm(harness: string) {
  if (!isAdapter(harness)) return;
  const form = forms[harness];
  return 'redirect' in form ? form : undefined;
}

export function officialURL(harness: string, raw: string | null, browser = false): string | null {
  if (!raw || raw.length > 8192 || !/^[!-~]+$/.test(raw) || /[#\\]/.test(raw)) return null;
  if (!isAdapter(harness) || forms[harness].flow === 'native') return null;
  const web = browser ? browserLogin(harness) : undefined;
  const base = web?.login ?? forms[harness].login;
  if (forms[harness].flow === 'device' && !web) return raw === base ? raw : null;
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
  if (web) {
    const fixed = Object.entries(web.parameters);
    if (
      keys.size !== fixed.length + 2 ||
      fixed.some(([k, value]) => query.get(k) !== value) ||
      !['state', 'code_challenge'].every((key) => /^[a-zA-Z0-9_-]{43}$/.test(query.get(key) ?? ''))
    )
      return null;
  }
  if (
    forms[harness].flow === 'callback' &&
    (query.get('code_challenge_method') !== 'S256' ||
      !/^[a-zA-Z0-9_-]{43}$/.test(query.get('code_challenge') ?? '') ||
      !query.get('state') ||
      query.get('redirect_uri') !== callbackForm(harness)?.redirect)
  )
    return null;
  return raw;
}

export function matchesCallback(id: string, start: string | null, raw: string) {
  const form = callbackForm(id);
  if (
    !start ||
    !form ||
    !officialURL(id, start) ||
    raw.length > 8192 ||
    !/^[!-~]+$/.test(raw) ||
    /[#\\]/.test(raw)
  )
    return false;
  if (form.loginKind === 'google' && /^4\/[A-Za-z0-9._~+-]{20,4094}$/.test(raw)) return true;
  if (!raw.startsWith(form.redirect + '?')) return false;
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
