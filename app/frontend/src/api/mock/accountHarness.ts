/** Public examples used by the account simulator and the parameterized HP suite. */
import type { AccountHarnessV2, AccountSettings, PersonalPatch, ModelQuery } from '@/types/api';
import { ApiError } from '../errors';

import forms from '@/lib/harnessIndex.json';
import { isAdapter } from '@/lib/personal';

export const mockHarnessIds = Object.keys(forms);

export function mockHarness(id: string): AccountHarnessV2 {
  const { display_name, icon_key, features } = isAdapter(id)
    ? forms[id]
    : {
        display_name: id,
        icon_key: id,
        features: {
          connections: 'single',
          group_by: 'flat',
          methods: ['api_key'],
          custom_endpoint: false,
          edit_efforts: false,
          verify_tools: false,
        },
      };
  return {
    harness_id: id,
    display_name,
    icon_key,
    features: structuredClone(features) as AccountHarnessV2['features'],
    global_enabled: true,
    personal_enabled: true,
    available: true,
    reason: null,
    auth_status: 'authenticated',
    auth_account: null,
    connection_status: 'connected',
    connection_message: null,
    default_model: null,
    default_effort: null,
    files: null,
    models: [],
    supported_usage_fields: { context: false, five_hour: false, week: false },
    checked_at: '',
  };
}

export function mockSlice<T extends { id: string; label?: string | null }>(
  models: T[],
  revision: string,
  query: ModelQuery = {},
) {
  const q = query.q?.toLowerCase() ?? '';
  const rows = models.filter(
    (m) =>
      query.ids?.includes(m.id) ?? [m.id, m.label].some((name) => name?.toLowerCase().includes(q)),
  );
  const cursor = Number(query.cursor ?? '0');
  const end = query.ids ? rows.length : cursor + (query.limit ?? 50);
  const complete = end >= rows.length;
  return structuredClone({
    models: rows.slice(cursor, end),
    catalog: { revision, complete, next_cursor: complete ? null : String(end) },
  });
}

export function mockModel(m: AccountHarnessV2['models'][number]) {
  return {
    catalog_state: 'ready' as const,
    catalog_status: 'listed' as const,
    ...m,
  };
}

export function mockAccount(harnesses: AccountHarnessV2[], stored?:AccountSettings) {
  const previous = new Map(
    harnesses.map((h) => [h.harness_id, new Map(h.models.map((m) => [m.id, m]))]),
  );
  const settings: AccountSettings = stored ?? {
    preferences_version: 2,
    settings_revision: 1,
    first_use_confirmed: false,
    last_root_harness_id: null,
    last_root_combo: null,
    title_config: null,
    branch_summary: null,
    voice_input: null,
    approval_mode: 'auto',
    search_enabled: true,
    response_verbosity: 'default',
    harness_preferences: Object.fromEntries(
      harnesses.map((h) => [
        h.harness_id,
        {
          default: null,
          hidden_models: [],
        },
      ]),
    ),
  };
  return {
    settings,
    getAccountCapabilities: async (firstUse = false) =>
      structuredClone({
        queue_prefer_steer: true,
        harnesses: harnesses.map((h) => ({
          catalog_state: 'ready' as const,
          ...(firstUse && isAdapter(h.harness_id) ? { program_detected: true } : {}),
          ...h,
          ...mockSlice(h.models.map(mockModel), h.harness_id + ':' + h.models.length),
        })),
      }),
    queryModels: async (id: string, query: ModelQuery) => {
      const rows = harnesses.find((h) => h.harness_id === id)?.models.map(mockModel) ?? [];
      if (query.recover) {
        const current = rows.find((m) => m.id === query.recover);
        const original = current ?? previous.get(id)?.get(query.recover);
        const matches = rows.filter(
          (m) =>
            original?.native_id && original.connection_id &&
            !(current?.available && current.catalog_state === 'ready') &&
            m.native_id === original.native_id && m.connection_id !== original.connection_id &&
            m.available && m.catalog_state === 'ready' && m.catalog_status !== 'unconfirmed',
        );
        return mockSlice(matches, id + ':' + rows.length, query);
      }
      return mockSlice(rows, id + ':' + rows.length, query);
    },
    getPersonalSettings: async () => structuredClone(settings),
    async patchPersonalSettings(patch: PersonalPatch, revision: number) {
      if (settings.settings_revision !== revision)
        throw new ApiError(409, { code: 'REVISION_CONFLICT', message: '已更改', retryable: false });
      const { confirm_selection, harness_preferences, composer_choice, ...common } = patch;
      const next = structuredClone(settings);
      Object.assign(next, common);
      if (composer_choice) {
        const { harness_id, model, effort } = composer_choice;
        next.last_root_harness_id = harness_id;
        next.last_root_combo = model ? { model, effort } : null;
        if (model && next.harness_preferences[harness_id])
          next.harness_preferences[harness_id].default = { model, effort };
      }
      if (confirm_selection) {
        const { harness_id, model, effort } = confirm_selection;
        const choice = harness_preferences?.[harness_id]?.default;
        if (!next.first_use_confirmed && choice?.model === model && choice.effort === effort) {
          next.last_root_harness_id = harness_id;
          next.last_root_combo = { model, effort };
        }
        next.first_use_confirmed = true;
      }
      for (const [id, fields] of Object.entries(harness_preferences ?? {})) {
        const pref = Object.assign(next.harness_preferences[id], fields);
        if (fields.default === null && next.last_root_harness_id === id)
          next.last_root_combo = null;
        if (fields.default && !fields.hidden_models)
          pref.hidden_models = pref.hidden_models.filter((m) => m !== fields.default!.model);
        if (
          pref.hidden_models.some(
            (m) =>
              pref.default?.model === m ||
              (next.configuration_model?.harness_id === id && next.configuration_model.model === m),
          )
        )
          throw new ApiError(422, {
            code: 'MODEL_VISIBILITY_CONFLICT',
            message: '请先改选',
            retryable: false,
          });
      }
      if (JSON.stringify(next) !== JSON.stringify(settings)) next.settings_revision++;
      Object.assign(settings, next);
      return structuredClone(settings);
    },
  };
}
