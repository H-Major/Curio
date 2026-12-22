import type { ResponseVerbosity } from '@/types/api';

export const RESPONSE_VERBOSITY_OPTIONS: ReadonlyArray<{
  value: ResponseVerbosity;
  label: string;
  description: string;
}> = [
  { value: 'concise', label: '简洁', description: '直奔重点和结论，少铺垫' },
  { value: 'balanced', label: '均衡', description: '重点清晰、细节适中（默认）' },
  { value: 'detailed', label: '详尽', description: '全面展开，附带详细说明和举例' },
] as const;
