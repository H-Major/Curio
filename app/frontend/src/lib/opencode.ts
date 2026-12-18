import type { GlobalSettings, ModelCapability } from '@/types/api';
import type { OpenCodeConnection, OpenCodeSource } from '@/types/opencode';

export const openCodePages = {
  connection: '连接',
  providers: '提供商',
  models: '模型',
} as const;
export type OpenCodePage = keyof typeof openCodePages;
export const effortPresets = ['default', 'low', 'medium', 'high', 'xhigh', 'max'];
export const effortPattern = /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$/;

export function providerName(c: OpenCodeConnection) {
  return c.kind === 'free' ? 'OpenCode Free' : c.alias;
}

export function providerId(c: OpenCodeConnection) {
  return c.kind === 'provider' ? c.provider : c.kind;
}

export function openCodeUses(s: GlobalSettings) {
  return [
    {
      key: 'default',
      label: '默认问答',
      id: s.harness_preferences?.opencode?.model,
      effort: s.harness_preferences?.opencode?.effort,
    },
    {
      key: 'title',
      label: '标题辅助',
      id: s.title_config?.harness_id === 'opencode' ? s.title_config.model : null,
      effort: s.title_config?.effort,
    },
    {
      key: 'summary',
      label: '分支摘要',
      id: s.branch_summary?.harness_id === 'opencode' ? s.branch_summary.model : null,
      effort: s.branch_summary?.effort,
    },
  ] as const;
}

export const GO_WARNING = '超限后可能扣工作区余额，由 Console 的 Use balance 设置决定。';
export const FREE_WARNING = '额度有限，部分免费模型可能留存数据或用于改进。避免提交敏感资料。';

export const sourceNames: Record<NonNullable<ModelCapability['source']>, string> = {
  account: 'DeepSeek 账号',
  api_key: 'DeepSeek API Key',
  google: 'Google',
  gemini_key: 'Gemini API Key',
  free: '免费',
  go: 'Go',
  zen: 'Zen',
  provider: '提供商',
  custom: '兼容服务',
};

export function sourceKey(model: ModelCapability) {
  return [model.connection_id, model.source].join(':');
}

export function sourceLabel(model: ModelCapability) {
  if (!model.source) return '';
  if (model.source === 'google' || model.source === 'gemini_key') return model.connection_label || '';
  return sourceNames[model.source] + '（' + model.connection_label + '）';
}

export function billingLabel(model: ModelCapability) {
  if (model.source === 'account') return 'DeepSeek 账号额度';
  if (model.source === 'api_key') return 'DeepSeek API 单独计费';
  if (model.source === 'google') return 'Google 账号额度';
  if (model.source === 'gemini_key') return 'Gemini API 单独计费';
  if (model.billing === 'unknown') return '费用待核实';
  if (model.billing === 'free') return '免费';
  if (model.source === 'go') return 'Go 订阅 · 超限可能扣余额';
  if (model.source === 'zen') return 'Zen · 工作区余额';
  return '按提供商规则计费';
}

export function modelDetails(model: ModelCapability) {
  if (!model.native_id) return '';
  return [model.connection_label, billingLabel(model), model.native_id].join(' · ');
}

// 旧记录保留精确标识。失去连接后仍显示原始服务和模型，避免展示内部连接版本号。
export function historicalModel(id: string) {
  if (id.startsWith('dsh-')) return 'DeepSeek Harness（原连接或模型不可用）';
  if (id.startsWith('agy:')) return 'Antigravity（原连接或模型不可用）';
  const match = /^oc:[^:]+:(free|go|zen|provider|custom):[^:]+:(.+)$/.exec(id);
  return match ? match[2] + '（' + sourceNames[match[1] as OpenCodeSource] + '）' : id;
}
