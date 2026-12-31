export const frontend = {
  title: '前端 · 搜索页',
  model: 'Gemini Pro',
  effort: 'medium',
  question: '帮我联调搜索页，输入关键词后一直报错。',
  answer: 'GET /api/search?keyword=curio 返回 400。需要确认后端的参数名。',
  followUp: '问一下后端 Agent，改好后跑测试。',
  result: '已把 keyword 改为 q，接口返回 200。',
};

export const backend = {
  title: '后端 · 搜索接口',
  model: 'GPT-6.3 Astra',
  effort: 'high',
  question: '启动搜索服务，准备和前端联调。',
  answer: '服务已启动，GET /api/search 可以联调了。',
};

export const exchange = [
  '我传了 keyword，接口返回 400。应该用哪个参数？',
  '刚查了路由，参数是 q。我试了 GET /api/search?q=curio，返回 200。',
];

const deepseek = 'DeepSeek V4.1 Flash';
export const projects = [
  {
    name: 'search-ui',
    host: 'MacBook Pro',
    sessions: [
      frontend,
      { title: '搜索框测试清单', model: deepseek },
      { title: '移动端适配', model: frontend.model },
    ],
  },
  {
    name: 'search-api',
    host: 'Linux',
    sessions: [
      backend,
      { title: '索引性能优化', model: backend.model },
      { title: '整理接口文档', model: deepseek },
    ],
  },
  {
    name: 'design-system',
    host: 'MacBook Pro',
    sessions: [
      { title: '暗色主题配色', model: frontend.model },
      { title: '组件评审', model: 'Claude Opus 5.5' },
    ],
  },
];
