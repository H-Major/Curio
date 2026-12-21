import { FREE_WARNING } from '@/lib/opencode';
import {
  formFor,
  supportsMethod,
  isAdapter,
  type Adapter,
  type NewConnection,
} from '@/lib/personal';
import type { HarnessFeatures, PersonalConnection, PersonalPage } from '@/types/api';
import type { SessionContext } from '@/types/auth';

export function canExecute(c: PersonalConnection, entry: SessionContext['entry'] | undefined) {
  return (
    !c.needs_reauth &&
    !c.pending_approval &&
    !c.error &&
    (entry === 'local' || (entry === 'public' && c.remote_allowed))
  );
}

export interface Choice {
  kind: NewConnection['kind'];
  title: string;
  detail: string;
  notice?: { instruction: string; description: string; warning: string };
}
const subscription: Partial<Record<Adapter, Pick<Choice, 'title' | 'notice'>>> = {
  codex: {
    title: '登录 Codex',
    notice: {
      instruction:
        '请先在自己的 ChatGPT 账号中进入「设置 → 安全」，打开「为 Codex、Excel、PowerPoint 和 Word 启用设备代码登录」。',
      description:
        '使用设备代码登录远程或无头环境中的 Codex，或通过浏览器登录 Excel、PowerPoint 和 Word 中的 ChatGPT。',
      warning: '请谨慎使用设备代码，因为设备代码可能遭到网络钓鱼攻击。切勿与他人分享设备代码。',
    },
  },
  antigravity: { title: '登录 Google 账号' },
  dsh: { title: '登录 DeepSeek 账号' },
  opencode: { title: '登录 OpenCode' },
};
export function deviceNotice(harness: string) {
  return isAdapter(harness) ? subscription[harness]?.notice : undefined;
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
const genericKey = { title: 'API Key', detail: '提交给所选服务。' };
const workspaceDetail = 'Go 与 Zen 共用所选工作区的连接。';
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
      detail: flow === 'provider' ? workspaceDetail : '请使用本人的账号授权。',
    });
  if (page.key_supported) {
    if (flow !== 'provider')
      result.push({
        kind: flow === 'callback' ? 'gemini_key' : 'api_key',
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
          title: '官方提供商',
          kind: 'provider',
          detail: '提交给所选提供商。',
        });
    }
    if (flow === 'provider' || flow === 'confirm' || flow === 'generic')
      result.push({
        title: '自定义服务',
        kind: 'custom',
        detail: '仅发送给你选择的已批准服务。',
      });
  }
  return features ? result.filter((item) => supportsMethod(features, item.kind)) : [];
}
