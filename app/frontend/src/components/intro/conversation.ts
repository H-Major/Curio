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

const moonShow = project('moon-show', uiProject.host, '#96aaff');
const soundLab = project('sound-lab', apiProject.host, '#ed9ed7');

export const agentChats = {
  client: {
    project: moonShow,
    title: '月球短剧',
    model: frontend.model,
    effort: frontend.effort,
    question: '给天文馆的登月短剧写个开场。',
    answer: '远处，陨石砸进月面。轰！宇航员猛地回头。',
    followUp: '问问音效师，月球上真能听见吗？再改一版。',
    result: '白光一闪，月尘无声扬起。\n\n切进头盔。咚，咚。是他的心跳。',
  },
  source: {
    project: soundLab,
    title: '音效设计',
    model: backend.model,
    effort: backend.effort,
    question: '这是短剧的科学顾问。',
    answer: '上次出舱那场戏，我们一起做过音效。',
    contact: 'advisor',
  },
  advisor: {
    project: soundLab,
    title: '科学顾问',
    model: 'DeepSeek V4.1',
    effort: 'high',
    question: '这是负责环幕的分镜师。',
    answer: '我们刚对过第一幕的机位。',
    contact: 'artist',
  },
  artist: {
    project: moonShow,
    title: '环幕分镜',
    model: 'Claude Opus 5.5',
    effort: 'medium',
    question: '开场怎么让观众身临其境？',
    answer: '让观众透过宇航员的面罩看月球。',
  },
} as const;

export type AgentId = keyof typeof agentChats;

// Only the message text crosses chats. The lead-in stays with the sender.
type AgentMessage = { from: AgentId; to: AgentId; lead?: string; text: string };
export const agentMessages: readonly AgentMessage[] = [
  {
    from: 'client',
    to: 'source',
    lead: '我去问问音效师。',
    text: '远处陨石撞上月面，他能听见吗？',
  },
  {
    from: 'source',
    to: agentChats.source.contact,
    lead: '我再找上次的科学顾问确认。',
    text: '撞击声能传进头盔吗？该留什么声音？',
  },
  {
    from: 'advisor',
    to: agentChats.advisor.contact,
    lead: '得看视角。我去问分镜师。',
    text: '陨石撞上月面时，镜头怎么切？',
  },
  { from: 'artist', to: 'advisor', text: '先拍月面远景，白光一闪就切进头盔。' },
  { from: 'advisor', to: 'source', text: '月面近乎真空，远景无声。切进头盔后能听见心跳。' },
  { from: 'source', to: 'client', text: '去掉轰鸣。白光一闪，切进头盔，留两声心跳。' },
];

function participant(agent: AgentId) {
  return { ...agentChats[agent], agent };
}

export type Session = { title: string; model: string; agent?: AgentId };
type Chat = Session & { effort: string; question: string; answer: string; followUp?: string };
type DemoProject<T extends Session = Session> = ReturnType<typeof project> & {
  sessions: [T, ...Session[]];
};

export type Story = {
  local: DemoProject<Chat>;
  remote: DemoProject<Chat>;
  extra?: DemoProject;
  exchange?: string[];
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
    local: { ...moonShow, sessions: [participant('client'), participant('artist')] },
    remote: { ...soundLab, sessions: [participant('source'), participant('advisor')] },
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
