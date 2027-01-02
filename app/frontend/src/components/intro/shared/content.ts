import apple from '@/components/intro/apple.svg';
import linux from '@/components/intro/linux.svg';
import windows from '@/components/intro/windows11.svg';
import DeviceShowcase from '@/components/intro/DeviceShowcase.vue';
import AgentShowcase from '@/components/intro/AgentShowcase.vue';
import ToolsShowcase from '@/components/intro/ToolsShowcase.vue';
import { APP_VERSION } from '@/lib/appVersion';
import { downloadRelease as bundledRelease, releaseAsset } from '@/lib/projectLinks';
import type { ModelIconKey } from '@/lib/modelIconRules';

// Lead with the requested series, then prioritize flagship capability and adoption.
// Showcase entries have a documented route in docs/技术验证/介绍页供应商与模型图标核对.md.
const directModelIcons: ModelIconKey[] = [
  'chatgpt', 'gemini', 'deepseek', 'meta', 'kimi', 'minimax', 'zhipu', 'qwen',
  'hunyuan', 'ling', 'grok', 'doubao', 'mimo', 'mistral', 'stepfun', 'cohere',
  'nvidia', 'longcat', 'wenxin', 'spark', 'alibaba', 'bytedance',
  'deepmind', 'aws', 'baichuan', 'cerebras', 'aionlabs', 'arcee',
  'liquid', 'morph', 'openbmb', 'perceptron', 'poolside', 'primeintellect', 'reka',
  'relace', 'sakana', 'sensenova', 'subq', 'tencent', 'upstage',
];

const aggregatedModelIcons: ModelIconKey[] = [
  'gemma', 'nova', 'ibm', 'microsoft', 'ai2', 'perplexity', 'thinkingmachines', 'elorian', 'nexagi',
  'particle', 'prismml', 'recursive', 'reflection', 'ricursiveai',
];

export const modelIcons: ModelIconKey[] = [...directModelIcons, ...aggregatedModelIcons, 'claude'];

export const highlights = [
  {
    id: 'devices',
    title: '多端互联',
    subtitle: '通过 Curio 官方中转服务器，用手机或电脑远程访问工作区。',
    description: '电脑切换查看 Mac 上的鸟鸣地图和 Linux 上的录音分析，手机独立选择设备。',
    component: DeviceShowcase,
  },
  {
    id: 'agents',
    title: '多 Agent 跨设备协作',
    subtitle: '帮 Agent 互留「联系方式」，剩下的就让它们自己聊。',
    description: '编剧问音效师能否听见月面撞击声。音效师找科学顾问，顾问再联系熟悉的分镜师。四个 Agent 跨设备接力，把轰鸣改成了头盔里的心跳。',
    component: AgentShowcase,
  },
  {
    id: 'tools',
    title: '随时查看文件、运行命令',
    subtitle: 'Curio 内置文件管理器、编辑器、终端和 Git 工具，从手机、平板或电脑都能远程查看文件、修改代码、运行命令。',
    description: '在右侧栏查看潜艇游戏的氧气补给代码，运行测试，核对 Git 差异并引用关卡设计。',
    component: ToolsShowcase,
  },
];

export function introRelease(portal: boolean) {
  const published = portal
    ? document.querySelector<HTMLTitleElement>('title[data-curio-release]')?.dataset.curioRelease
    : undefined;
  const downloadRelease = published && /^\d+\.\d+\.\d+$/.test(published)
    ? { version: published, prerelease: false }
    : bundledRelease;
  const headerVersion = portal ? `v${downloadRelease.version}` : APP_VERSION;
  const asset = (suffix: string) => releaseAsset(suffix, downloadRelease.version);

  // Through 0.5.13 Linux releases only contained x86_64 packages.
  const [major, minor, patch] = downloadRelease.version.split('.').map(Number);
  const armPackages = major > 0 || minor > 5 || (minor === 5 && patch > 13);
  const downloads: {
    name: string;
    icon: string;
    architecture: string;
    packages: { label: string; href: string; recommended?: boolean }[];
  }[] = [
    {
      name: 'Windows',
      icon: windows,
      architecture: armPackages ? 'x64 · ARM64' : 'x64',
      packages: armPackages ? [
        { label: 'EXE x64', href: asset('windows-x64-setup.exe') },
        { label: 'ZIP x64', href: asset('windows-x64-portable.zip') },
        { label: 'EXE ARM64', href: asset('windows-arm64-setup.exe') },
        { label: 'ZIP ARM64', href: asset('windows-arm64-portable.zip') },
      ] : [
        { label: '.exe 安装版', href: asset('windows-x64-setup.exe'), recommended: true },
        { label: 'ZIP 便携版', href: asset('windows-x64-portable.zip') },
      ],
    },
    {
      name: 'macOS',
      icon: apple,
      architecture: 'Apple 芯片 · macOS 14+',
      packages: [{ label: '.dmg', href: asset('macos-arm64.dmg') }],
    },
    {
      name: 'Linux',
      icon: linux,
      architecture: armPackages ? 'x86_64 · ARM64' : 'x86_64',
      packages: [
        { label: armPackages ? 'AppImage x86_64' : 'AppImage', href: asset('linux-x86_64.AppImage') },
        { label: armPackages ? '.deb x86_64' : '.deb', href: asset('linux-amd64.deb') },
        { label: armPackages ? 'tar.gz x86_64' : 'tar.gz', href: asset('linux-x86_64.tar.gz') },
        ...(armPackages ? [
          { label: 'AppImage ARM64', href: asset('linux-aarch64.AppImage') },
          { label: '.deb ARM64', href: asset('linux-arm64.deb') },
          { label: 'tar.gz ARM64', href: asset('linux-arm64.tar.gz') },
        ] : []),
      ],
    },
  ];
  return { headerVersion, downloadRelease, downloads };
}

export const introQuestions = (demo: boolean) => demo
  ? [
      {
        title: '如何开始体验？',
        answer: '点首屏「立即体验Curio」，使用分享者开放的模型。',
      },
      {
        title: '体验内容会和谁共享？',
        answer: '所有体验者都能查看、编辑和删除共享工作区的草稿、附件和对话。',
      },
      {
        title: '如何换设备继续？',
        answer: '在新设备上打开同一条链接，点首屏「立即体验Curio」。',
      },
    ]
  : [
      {
        title: '需要安装所有 Harness 吗？',
        answer:
          '不用，接入一款就能开始。Curio 会自动查找电脑上已有的 AI 工具，也可以在欢迎页一键安装。',
      },
      {
        title: '订阅 ChatGPT 还要 API Key 吗？',
        answer:
          '如果订阅包含 Codex，就不用另配 API Key。首次使用前可先在电脑上登录 Codex，Curio 会自动查找已有连接。进入工作区后也能在「设置 → Harness 设置 → Codex」添加账号。',
      },
      {
        title: '我有 API Key，怎么接入想用的模型？',
        answer:
          '首次使用时，如果没有可选模型，点欢迎页的「使用 API Key」。选择供应商，填写或复用 Key，按需安装兼容的 Harness，再点「配置并继续」。进入工作区后可在「设置 → API Key 管理」添加或调整连接。',
      },
      {
        title: '怎么用手机接着电脑上的任务？',
        answer:
          '在电脑上打开「设置 → 远程连接」，登录中转账号并允许其他设备连接。保持电脑在线并运行 Curio。用手机浏览器打开官网，点「远程连接」，登录同一账号后选中这台电脑。',
      },
      {
        title: '怎样让两个 Agent 一起做任务？',
        answer:
          '把另一个会话拖进输入框，或输入 @ 选择会话，再写下要协作的内容。例如，让前端 Agent 向后端确认接口参数。引用只允许发消息，不会开放对方的聊天记录或文件。',
      },
      {
        title: '用手机发出的命令在哪里执行？',
        answer:
          '命令在项目所在的电脑上执行。打开绑定了工作目录的开发项目，在右侧栏的「终端」里运行测试，再到「Git」查看改动。手机上不用安装开发工具。',
      },
      {
        title: '对话和文件保存在哪里？',
        answer:
          '对话、草稿和附件默认保存在运行 Curio 的电脑上。提问时，所选模型服务会收到问题、相关上下文和用到的文件内容。通过中转站连接时，中转站也能读取转发的内容。',
      },
    ];
