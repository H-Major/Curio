import type { ModelCapability } from '@/types/api';
import type { OpenCodeSource } from '@/types/opencode';

export const GO_WARNING = '超限后可能扣工作区余额，由 Console 的 Use balance 设置决定。';
export const FREE_WARNING = '额度有限，部分免费模型可能留存数据或用于改进。避免提交敏感资料。';

export const sourceNames: Record<OpenCodeSource, string> = {
  free: '免费',
  go: 'Go',
  zen: 'Zen',
  provider: '供应商',
  custom: '兼容服务',
};

export function sourceKey(model: ModelCapability) {
  return [model.connection_id, model.source].join(':');
}

export function sourceLabel(model: ModelCapability) {
  if (!model.source) return '';
  return sourceNames[model.source] + '（' + model.connection_label + '）';
}

export function billingLabel(model: ModelCapability) {
  if (model.billing === 'unknown') return '费用待核实';
  if (model.billing === 'free') return '免费 · 额度有限';
  if (model.source === 'go') return 'Go 订阅 · 超限可能扣余额';
  if (model.source === 'zen') return 'Zen · 工作区余额';
  return '按供应商规则计费';
}

export function modelDetails(model: ModelCapability) {
  if (!model.native_id) return '';
  return [model.connection_label, billingLabel(model), model.native_id].join(' · ');
}

// 旧记录保留精确标识。失去连接后仍显示原始服务和模型，避免展示内部连接版本号。
export function historicalModel(id: string) {
  const match = /^oc:[^:]+:(free|go|zen|provider|custom):[^:]+:(.+)$/.exec(id);
  return match ? match[2] + '（' + sourceNames[match[1] as OpenCodeSource] + '）' : id;
}
