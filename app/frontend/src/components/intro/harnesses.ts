import index from '@/lib/harnessIndex.json';

// Public examples only. Actual models come from the user's connection in the workspace.
export const harnesses = [
  {
    ...index.codex,
    connection: 'ChatGPT 订阅或 OpenAI API Key',
    models: ['GPT-6.2 Sol', 'GPT-6.3 Astra'],
  },
  {
    ...index.opencode,
    connection: 'OpenCode 账号、Console Key 或服务商 API Key',
    models: ['Claude Sonnet 5.5', 'Claude Opus 4.8'],
  },
  {
    ...index.antigravity,
    connection: 'Google 订阅或 Gemini API Key',
    models: ['Gemini 4 Ne', 'Gemini 4 He'],
  },
  {
    ...index.dsh,
    connection: 'DeepSeek 订阅、官方 API Key 或管理员允许的自定义服务',
    models: ['DeepSeek V4 Pro', 'DeepSeek V4.1 Flash'],
  },
];

export const demoEfforts = [
  { value: 'low', label: '低' },
  { value: 'medium', label: '中' },
  { value: 'high', label: '高' },
];

export function demoHarness(id: string) {
  return harnesses.find((item) => item.icon_key === id)!;
}
