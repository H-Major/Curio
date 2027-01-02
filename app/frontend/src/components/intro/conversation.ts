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

export const agentScript = {
  title: '月球短剧',
  model: frontend.model,
  effort: frontend.effort,
  question: '给天文馆的登月短剧写个开场。',
  answer: '一颗陨石砸进月面，轰的一声，宇航员猛地回头。',
  followUp: '问问音效师，月球上真能听见吗？再改一版。',
  result: '陨石落下，月尘腾起。头盔里，只有他自己的心跳。咚，咚。',
};
const sound = {
  title: '音效设计',
  model: backend.model,
  effort: backend.effort,
  question: '和科学顾问一起把关登月这场戏的声音。',
  answer: '我会逐个核对宇航员能听到的声音。',
};
const advisor = { title: '科学顾问', model: deepseek };

export type Session = { title: string; model: string };
type Chat = Session & { effort: string; question: string; answer: string; followUp?: string };
type DemoProject<T extends Session = Session> = ReturnType<typeof project> & {
  sessions: [T, ...Session[]];
};

export type Story = {
  local: DemoProject<Chat>;
  remote: DemoProject<Chat>;
  extra?: DemoProject;
  exchange?: string[];
  review?: { advisor: Session; question: string; reply: string };
};

export const stories = {
  preview: {
    local: {
      ...uiProject,
      sessions: [
        frontend,
        { title: '搜索框测试清单', model: deepseek },
        { title: '移动端适配', model: frontend.model },
      ],
    },
    remote: {
      ...apiProject,
      sessions: [backend, { title: '索引性能优化', model: backend.model }, documentation],
    },
    extra: {
      ...project('design-system', uiProject.host, '#c39aff'),
      sessions: [
        { title: '暗色主题配色', model: frontend.model },
        { title: '组件评审', model: 'Claude Opus 5.5' },
      ],
    },
    exchange,
  },
  devices: {
    local: {
      ...project('dawn-map', uiProject.host, '#ffba65'),
      sessions: [
        {
          title: '清晨五点的鸟鸣地图',
          model: frontend.model,
          effort: frontend.effort,
          question: '把今天清晨的录音标在地图上。',
          answer: '沿河标了三个点。点开老桥，能听到五点零三分的第一声鸟鸣。',
        },
        { title: '河岸录音路线', model: deepseek },
        { title: '手绘鸟种图标', model: frontend.model },
      ],
    },
    remote: {
      ...project('bird-audio', apiProject.host, '#5ad8bd'),
      sessions: [
        {
          title: '辨认老桥下的鸟叫',
          model: backend.model,
          effort: backend.effort,
          question: '老桥那段录音里，最先叫的是谁？',
          answer: '05:03 有一串清亮的哨音，听起来像乌鸫。我把这段单独剪出来了。',
        },
        { title: '滤掉桥上的车声', model: deepseek },
        { title: '生成鸟鸣频谱图', model: backend.model },
      ],
    },
    extra: {
      ...project('field-notes', uiProject.host, '#95cc71'),
      sessions: [
        { title: '乌鸫观察日记', model: frontend.model },
        { title: '周末观鸟手册', model: 'Claude Opus 5.5' },
      ],
    },
  },
  agents: {
    local: {
      ...project('moon-show', uiProject.host, '#96aaff'),
      sessions: [
        agentScript,
        { title: '环幕分镜', model: deepseek },
        { title: '小观众提问', model: frontend.model },
      ],
    },
    remote: {
      ...project('sound-lab', apiProject.host, '#ed9ed7'),
      sessions: [sound, { title: '舱内无线电', model: backend.model }, advisor],
    },
    exchange: [
      '陨石在远处砸中月面，宇航员能听到轰鸣吗？',
      '听不到。让撞击无声，留一阵头盔里的心跳吧。',
    ],
    review: {
      advisor,
      question: '隔着几百米，撞击声能传到头盔里吗？',
      reply: '月面近乎真空，传不过去。他倒是能听到自己的心跳。',
    },
  },
  tools: {
    local: {
      ...project('pixel-dive', uiProject.host, '#4cc9ec'),
      sessions: [
        {
          title: '潜艇氧气补给',
          model: frontend.model,
          effort: frontend.effort,
          question: '潜艇捡到气泡后氧气条溢出了，帮我修一下。',
          answer: '每个气泡补 25 点，最多加到 100。还剩 90 点时捡到气泡，氧气条刚好填满。',
        },
      ],
    },
    remote: {
      ...project('reef-art', apiProject.host, '#ff957a'),
      sessions: [
        {
          title: '珊瑚礁像素图',
          model: backend.model,
          effort: backend.effort,
          question: '给潜艇关卡画一片珊瑚礁。',
          answer: '珊瑚之间留了一条气泡小径。',
        },
      ],
    },
  },
} satisfies Record<string, Story>;

export type StoryId = keyof typeof stories;
