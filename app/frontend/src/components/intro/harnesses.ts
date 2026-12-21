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
    connection: 'Gemini API Key',
    models: ['Gemini 3.1 Pro', 'Gemini 3.8 Flash'],
  },
  {
    ...index.dsh,
    connection: 'DeepSeek 订阅、官方 API Key 或管理员允许的自定义服务',
    models: ['DeepSeek V4 Pro', 'DeepSeek V4.1 Flash'],
  },
];
