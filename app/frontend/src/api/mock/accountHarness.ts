/** Public examples used by the account simulator and the parameterized HP suite. */
import type { AccountHarnessV2, AccountSettings, PersonalPatch } from '@/types/api';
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

export function mockAccount(harnesses: AccountHarnessV2[], stored?:AccountSettings) {
  const settings: AccountSettings = stored ?? {
    preferences_version: 2,
    settings_revision: 1,
    first_use_confirmed: false,
    last_root_harness_id: null,
    last_root_combo: null,
    title_config: null,
    branch_summary: null,
    search_enabled: true,
    response_verbosity: 'balanced',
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
    getAccountCapabilities: async () => structuredClone({ harnesses }),
    getPersonalSettings: async () => structuredClone(settings),
    async patchPersonalSettings(patch: PersonalPatch, revision: number) {
      if (settings.settings_revision !== revision)
        throw new ApiError(409, { code: 'REVISION_CONFLICT', message: '已更改', retryable: false });
      const { confirm_selection, harness_preferences, ...common } = patch;
      const next = structuredClone(settings);
      Object.assign(next, common);
      if (confirm_selection) next.first_use_confirmed = true;
      for (const [id, fields] of Object.entries(harness_preferences ?? {})) {
        const pref = Object.assign(next.harness_preferences[id], fields);
        if (fields.default && !fields.hidden_models)
          pref.hidden_models = pref.hidden_models.filter((m) => m !== fields.default!.model);
        if (
          pref.hidden_models.some(
            (m) =>
              pref.default?.model === m ||
              (next.title_config?.harness_id === id && next.title_config.model === m),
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
