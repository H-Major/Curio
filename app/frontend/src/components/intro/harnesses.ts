import index from '@/lib/harnessIndex.json';

// The product overview includes all supported connections, even those outside the demo.
const codex = { ...index.codex, connection: 'ChatGPT 订阅或 OpenAI API Key' };
const opencode = { ...index.opencode, connection: 'OpenCode 账号、Console Key 或服务商 API Key' };
export const harnesses = [
  codex,
  opencode,
  { ...index.antigravity, connection: 'Google 订阅或 Gemini API Key' },
  { ...index.dsh, connection: 'DeepSeek 订阅、官方 API Key 或自定义服务' },
  { ...index['workbuddy-code-cn'], connection: 'WorkBuddy Code CN 桌面账号' },
];

const labels = {
  default: '模型默认',
  low: '低（low）',
  medium: '中（medium）',
  high: '高（high）',
  xhigh: '超高（xhigh）',
  max: '最大（max）',
  ultra: '极限（ultra）',
  persistent: '持续（persistent）',
};

type Level = keyof typeof labels;

function model(label: string, contextWindow: string, defaultEffort: Level, levels: Level[]) {
  return {
    id: label,
    label,
    contextWindow,
    available: true,
    supports_effort: true,
    default_effort: defaultEffort,
    efforts: levels.map((value) => ({ value, label: labels[value] })),
  };
}

// The example levels follow the Codex ACP T15 catalog.
const codexLevels: Level[] = ['low', 'medium', 'high', 'xhigh', 'max', 'ultra'];
export const demoHarnesses = [
  {
    ...codex,
    models: [
      model('GPT-6.3 Astra', '1.05M', 'medium', [...codexLevels, 'persistent']),
      model('GPT-6.2 Sol', '1.05M', 'medium', codexLevels),
      model('GPT-6.1 Terra', '1.05M', 'medium', codexLevels),
      model('GPT-6 Astra', '1.05M', 'medium', codexLevels),
      model('GPT-6 Luna', '258K', 'low', ['low', 'medium', 'high', 'xhigh', 'max']),
    ],
  },
  {
    ...opencode,
    models: [
      model('DeepSeek V4.1 Flash 1214', '1M', 'default', ['default', 'low', 'high', 'max']),
      model('Gemini 4 Neon', '1M', 'default', ['default', 'low', 'high', 'xhigh']),
      model('Gemini Helium', '1M', 'default', ['default', 'low', 'high']),
      model('Claude Opus 5.5', '1M', 'default', ['default', 'low', 'medium', 'high', 'xhigh', 'max']),
    ],
  },
];

export function demoHarness(id: string) {
  return demoHarnesses.find((item) => item.icon_key === id)!;
}
