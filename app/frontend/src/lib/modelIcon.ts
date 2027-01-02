import { modelName } from '@/composables/useModelChoices';
import type { ModelCapability } from '@/types/api';
import { exactNames, qualifiedNames, series, type ModelIconKey } from './modelIconRules';

type CatalogModel = Partial<
  Pick<ModelCapability, 'native_id' | 'label' | 'connection_label' | 'source'>
>;
export type ModelInput = string | CatalogModel | null | undefined;

const connectionId = /^(?:oc:|agy:|dsh-)/i;

export function modelInitial(model: ModelInput): string {
  const label = typeof model === 'string' ? model : model?.label;
  const name = (label?.trim() || (typeof model === 'object' && model?.native_id) || '')
    .normalize('NFKC')
    .trim();
  if (connectionId.test(name)) return 'M';
  const leaf = name.slice(name.lastIndexOf('/') + 1);
  const first = leaf.match(/[\p{L}\p{N}]/u)?.[0];
  return first ? Array.from(first.toUpperCase())[0] : 'M';
}

function normalize(value: string) {
  const lower = value.normalize('NFKC').trim().toLowerCase();
  if (connectionId.test(lower)) return '';
  // Remove display annotations before finding the model in a nested provider path.
  const path = lower.split(/[[(·|]/u, 1)[0].trim();
  const leaf = path.slice(path.lastIndexOf('/') + 1);
  return leaf
    .replace(/^[^:]+:\s+/, '') // "Anthropic: Claude Sonnet …"
    .replace(/[:@#].*$/, '')
    .trim()
    .replace(/^~/, '')
    .replace(/[\s_\p{Dash_Punctuation}]+/gu, '-')
    .replace(/^(?:[a-z][a-z-]*\.)+(?=[a-z])/, ''); // global.anthropic.claude-…
}

function identify(value: string): ModelIconKey | undefined {
  const name = normalize(value);
  if (!name) return;
  if (/^(?:auto|router|model-router|free-models-router|自动选择)(?:-|$)/.test(name)) {
    return 'default';
  }
  const exact = exactNames.get(name);
  if (exact) return exact;

  // In a distill name the leftmost family identifies the release, later names
  // may describe the base. Only compare rule priorities at the same position.
  for (const word of name.matchAll(/[^-]+/g)) {
    const suffix = name.slice(word.index);
    for (const [pattern, icon] of qualifiedNames) {
      if (pattern.test(suffix)) return icon;
    }
    const family = series.get(word[0].replace(/\d.*$/, ''));
    if (family) return family;
  }
}

/** Only identify a display asset. Connection selectors and provider aliases are opaque. */
export function resolveModelIcon(model: ModelInput): ModelIconKey {
  if (!model) return 'default';
  if (typeof model === 'string') return identify(model) ?? 'default';
  const { native_id, label, connection_label, source } = model;
  const native = native_id && identify(native_id);
  if (native) return native;
  if (!label) return 'default';
  return identify(modelName({ label, connection_label, source })) ?? 'default';
}

// Index the URLs only. Each image is fetched when used, including on remote mounts.
const assets = import.meta.glob<string>('../assets/icons/models/*/*.svg', {
  eager: true,
  query: '?url&no-inline',
  import: 'default',
});

export function modelIconUrl(model: ModelInput, theme: 'light' | 'dark'): string {
  return modelIconAsset(resolveModelIcon(model), theme);
}

export function modelIconAsset(key: ModelIconKey, theme: 'light' | 'dark'): string {
  return assets['../assets/icons/models/' + theme + '/' + key + '.svg'];
}
