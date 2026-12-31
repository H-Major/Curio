import { folderColor } from '@/lib/accentTheme';

function project(name: string, host: string, icon_color: string) {
  return { name, host, icon_color, color: folderColor(icon_color) };
}

export const uiProject = project('search-ui', 'MacBook Pro', '#74baff');
export const apiProject = project('search-api', 'Linux', '#43d6aa');

export const frontend = {
  title: '前端 · 搜索页',
  model: 'Gemini Pro',
  effort: 'medium',
  question: '帮我联调搜索页，输入关键词后一直报错。',
  answer: 'GET /api/search?keyword=curio 返回 400。需要确认后端的参数名。',
  followUp: '问一下后端 Agent，改好后跑测试。',
  result: '已把 keyword 改为 q，搜索恢复正常，测试通过。',
};

export const backend = {
  title: '后端 · 搜索接口',
  model: 'GPT-6.3 Astra',
  effort: 'high',
  question: '启动搜索服务，准备和前端联调。',
  answer: '服务已启动，GET /api/search 可以联调了。',
};

export const routeCheck = '路由里定义的是 q。我用同一个关键词试一下。';
export const requests = [
  { path: '/api/search?keyword=curio', status: 400 },
  { path: '/api/search?q=curio', status: 200 },
];

export const exchange = [
  '我传了 keyword，接口返回 400。应该用哪个参数？',
  '把 keyword 换成 q 就可以了。我试过了，接口返回 200。',
];

const deepseek = 'DeepSeek V4.1 Flash';
const documentation = { title: '整理接口文档', model: deepseek };

export const pagination = {
  documentation,
  review: ['文档里下一页的参数也改了吗？', '改好了，用 cursor 传 next_cursor。'],
  frontend: {
    ...frontend,
    question: '搜索页加个「加载更多」。',
    answer: '按钮已经加好了。下一页的参数还需要确认。',
    followUp: '和后端确认分页方式，接好接口。',
    result: '已接入游标分页，第二页加载成功。',
  },
  backend: {
    ...backend,
    question: '加上分页，和文档确认一下。',
    answer: '分页已上线。',
  },
  exchange: [
    '下一页用 page 还是 cursor？',
    '用 cursor，传上次返回的 next_cursor。没有值就到末页了。',
  ],
};

export const projects = [
  {
    ...uiProject,
    sessions: [
      frontend,
      { title: '搜索框测试清单', model: deepseek },
      { title: '移动端适配', model: frontend.model },
    ],
  },
  {
    ...apiProject,
    sessions: [
      backend,
      { title: '索引性能优化', model: backend.model },
      documentation,
    ],
  },
  {
    ...project('design-system', 'MacBook Pro', '#c39aff'),
    sessions: [
      { title: '暗色主题配色', model: frontend.model },
      { title: '组件评审', model: 'Claude Opus 5.5' },
    ],
  },
];
