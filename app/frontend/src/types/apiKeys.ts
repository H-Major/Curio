export interface KeyProvider {
  id: string;
  name: string;
  url: string;
  targets: string[];
}
export interface KeyEntry {
  alias: string;
  base_url?: string;
  origin: string | null;
  shareable: boolean;
  id: string;
  provider: string;
  revision: number;
  group: string;
  suffix: string;
  enabled: boolean;
}
export interface KeyState {
  revision: number;
  reason: 'disabled' | 'unavailable' | null;
  entries: KeyEntry[];
}
export interface KeyPage {
  providers: KeyProvider[];
  harnesses: Record<string, KeyState>;
}
export interface CustomService {
  base_url: string;
  protocol: 'openai_chat' | 'anthropic_messages';
  model_id?: string;
}
export interface KeyChange {
  custom?: CustomService;
  provider: string;
  key?: string;
  replace_id?: string;
  remove_id?: string;
  source?: { native?: boolean; group?: string; harness: string; id: string; revision: number };
}
