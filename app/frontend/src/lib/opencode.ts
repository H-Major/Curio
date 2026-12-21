import type { PersonalSettings, ModelCapability } from '@/types/api';
import type { OpenCodeSource } from '@/types/opencode';

export const effortPresets = ['default', 'low', 'medium', 'high', 'xhigh', 'max'];
export const effortPattern = /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$/;

export function providerName(c: { kind: string; alias: string }) {
  return c.kind === 'free' ? 'OpenCode Free' : c.alias;
}

export function providerId(c: { kind: string; provider: string }) {
  return c.kind === 'provider' ? c.provider : c.kind;
}

export function openCodeUses(s: PersonalSettings) {
  return [
    {
      key: 'default',
      label: '默认模型',
      id: s.harness_preferences?.opencode?.model,
      effort: s.harness_preferences?.opencode?.effort,
    },
    {
      key: 'title',
      label: '自动起标题',
      id: s.title_config?.harness_id === 'opencode' ? s.title_config.model : null,
      effort: s.title_config?.effort,
    },
    {
      key: 'summary',
      label: '长对话自动总结',
      id: s.branch_summary?.harness_id === 'opencode' ? s.branch_summary.model : null,
      effort: s.branch_summary?.effort,
    },
  ] as const;
}

export const FREE_WARNING = '注意：部分免费模型可能会保存你的对话用于模型改进，请勿发送敏感信息。';

export const sourceNames: Record<NonNullable<ModelCapability['source']>, string> = {
  account: 'DeepSeek 账号',
  api_key: 'DeepSeek API Key',
  google: 'Google',
  gemini_key: 'Gemini API Key',
  free: '免费',
  go: 'Go',
  zen: 'Zen',
  provider: '服务商',
  custom: '自定义服务',
};

export function sourceKey(model: ModelCapability) {
  return [model.connection_id, model.source].join(':');
}

export function sourceLabel(model: ModelCapability) {
  if (!model.source) return '';
  if (model.source === 'google' || model.source === 'gemini_key') return model.connection_label || '';
  return sourceNames[model.source] + '（' + model.connection_label + '）';
}

// 旧记录保留精确标识。失去连接后仍显示原始服务和模型，避免展示内部连接版本号。
export function historicalModel(id: string) {
  if (id.startsWith('dsh-')) return 'DeepSeek Harness（原连接或模型不可用）';
  if (id.startsWith('agy:')) return 'Antigravity（原连接或模型不可用）';
  const match = /^oc:[^:]+:(free|go|zen|provider|custom):[^:]+:(.+)$/.exec(id);
  return match ? match[2] + '（' + sourceNames[match[1] as OpenCodeSource] + '）' : id;
}
