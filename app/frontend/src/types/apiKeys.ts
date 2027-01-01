export interface KeyProvider {
  id: string;
  name: string;
  url: string;
  targets: string[];
}
export interface KeyEntry {
  id: string;
  provider: string;
  revision: number;
  group: string;
  suffix: string;
  enabled: boolean;
}
export interface KeyState {
  revision: number;
  reason: 'disabled' | 'unavailable' | 'occupied' | null;
  entries: KeyEntry[];
}
export interface KeyPage {
  providers: KeyProvider[];
  harnesses: Record<string, KeyState>;
}
export interface KeyChange {
  provider: string;
  key?: string;
  replace_id?: string;
  remove_id?: string;
  source?: { harness: string; id: string; revision: number };
}
