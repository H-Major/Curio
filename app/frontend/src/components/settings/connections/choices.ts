import { FREE_WARNING } from '@/lib/opencode';
import {
  callbackForm,
  formFor,
  supportsMethod,
  isAdapter,
  type Adapter,
  type NewConnection,
} from '@/lib/personal';
import type { HarnessFeatures, PersonalConnection, PersonalPage } from '@/types/api';

export function canExecute(c: PersonalConnection) {
  return !c.needs_reauth && !c.pending_approval && !c.error;
}

export interface Choice {
  kind: NewConnection['kind'];
  title: string;
  detail: string;
  notice?: { instruction: string; description: string; warning: string };
}
type LoginChoice = Pick<Choice, 'title' | 'notice'> & {
  callbackHint?: string;
  localHint?: string;
  nativeHint?: string;
};
const subscription: Partial<Record<Adapter, LoginChoice>> = {
  codex: {
    title: '登录 Codex',
    notice: {
      instruction:
        '请先在自己的 ChatGPT 账号中进入「设置 → 安全」，打开「为 Codex、Excel、PowerPoint 和 Word 启用设备代码登录」。',
      description:
        '用于在手机或远程浏览器中通过设备码登录 Codex。',
      warning: '注意防钓鱼：只在 ChatGPT 官方页面输入设备码，切勿把设备码发给任何人。',
    },
  },
  antigravity: {
    title: '登录 Google 账号',
    callbackHint: '仅支持已开通且只有一个订阅方案的账号。',
    nativeHint: '没有找到本机账号。请先在这台电脑上登录 agy，再点「重新扫描本机账号」。',
    localHint: '这里可以复制 Gemini API Key。要同步本机 agy 登录，请使用「自动同步本机」。',
  },
  'workbuddy-code-cn': {
    title: '使用本机 WorkBuddy Code CN',
    nativeHint: '请在运行 Curio 的电脑上打开 WorkBuddy Code CN 并登录，然后点「重新扫描本机账号」。',
  },
  dsh: { title: '登录 DeepSeek 账号' },
  opencode: { title: '登录 OpenCode' },
};
export function loginChoice(harness: string) {
  return isAdapter(harness) ? subscription[harness] : undefined;
}
export function deviceNotice(harness: string) {
  return loginChoice(harness)?.notice;
}
const apiKeys: Partial<Record<Adapter, Pick<Choice, 'title' | 'detail'>>> = {
  codex: {
    title: 'OpenAI API Key',
    detail: '仅提交给 OpenAI 官方 API。',
  },
  antigravity: {
    title: 'Gemini API Key',
    detail: '提交到 Google Gemini API。',
  },
  dsh: {
    title: 'DeepSeek API Key',
    detail: '提交到 DeepSeek 官方服务。',
  },
};
const genericKey = { title: 'API Key', detail: '只发往所选服务。' };
const workspaceDetail = 'OpenCode Go 与 Zen 方案共用同一条工作区连接。';
export function choices(
  harness: string,
  page: PersonalPage,
  replace?: PersonalConnection,
  features?: HarnessFeatures,
) {
  const { flow } = formFor(harness);
  const result: Choice[] = [];
  const rest = page.connections.filter((c) => c.id !== replace?.id);
  if (features?.connections === 'single' && rest.length) return result;
  const consoleAvailable = flow !== 'provider' || !rest.some((c) => c.kind === 'console');
  if (page.login_supported && consoleAvailable && isAdapter(harness))
    result.push({
      ...(subscription[harness] ?? { title: '登录个人账号' }),
      kind: 'login',
      detail: flow === 'provider' ? workspaceDetail : '使用你自己的账号登录授权。',
    });
  if (page.key_supported) {
    if (flow !== 'provider')
      result.push({
        kind: callbackForm(harness)?.keyKind === 'gemini_key' ? 'gemini_key' : 'api_key',
        ...(isAdapter(harness) ? (apiKeys[harness] ?? genericKey) : genericKey),
      });
    if (flow === 'provider') {
      if (!rest.some((c) => c.kind === 'free'))
        result.push({ title: 'OpenCode Free', kind: 'free', detail: FREE_WARNING });
      if (consoleAvailable)
        result.push({ title: 'OpenCode 工作区 Key', kind: 'console', detail: workspaceDetail });
      if (
        Object.keys(page.providers).some(
          (k) => !rest.some((c) => c.kind === 'provider' && c.provider === k),
        )
      )
        result.push({
          title: '官方服务商',
          kind: 'provider',
          detail: 'API Key 只发往所选服务商。',
        });
    }
    if (flow === 'provider' || flow === 'confirm' || flow === 'generic')
      result.push({
        title: '自定义服务',
        kind: 'custom',
        detail: '填写服务地址和模型 ID。',
      });
  }
  return features ? result.filter((item) => supportsMethod(features, item.kind)) : [];
}
