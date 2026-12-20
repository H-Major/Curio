import { FREE_WARNING, GO_WARNING } from '@/lib/opencode';
import type { Adapter, NewConnection } from '@/lib/personal';
import type { PersonalConnection, PersonalPage } from '@/types/api';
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
}
const subscription: Record<Adapter, string> = {
  codex: '登录 Codex',
  antigravity: '登录 Google 账号',
  dsh: '登录 DeepSeek 账号',
  opencode: '登录 OpenCode',
};
const accountCost = 'Go 与 Zen 使用所选工作区额度。' + GO_WARNING;
export function choices(harness: Adapter, page: PersonalPage, replace?: PersonalConnection) {
  const result: Choice[] = [];
  const rest = page.connections.filter((c) => c.id !== replace?.id);
  if (harness === 'codex' && rest.length) return result;
  const consoleAvailable = harness !== 'opencode' || !rest.some((c) => c.kind === 'console');
  if (page.login_supported && consoleAvailable)
    result.push({
      title: subscription[harness],
      kind: 'login',
      detail:
        harness === 'opencode' ? accountCost : '仅使用你的账号和额度，授权后按服务商规则计费。',
    });
  if (page.key_supported) {
    if (harness === 'codex')
      result.push({
        title: 'OpenAI API Key',
        kind: 'api_key',
        detail: '仅提交给 OpenAI 官方 API，按该 Key 独立计费，不使用 ChatGPT 订阅额度。',
      });
    if (harness === 'antigravity')
      result.push({
        title: 'Gemini API Key',
        kind: 'gemini_key',
        detail: '提交到 Google Gemini API，独立计费，不使用 Google 订阅额度。',
      });
    if (harness === 'dsh')
      result.push({
        title: 'DeepSeek API Key',
        kind: 'api_key',
        detail: '提交到 DeepSeek 官方服务，按该 Key 使用的 API 额度计费。',
      });
    if (harness === 'opencode') {
      if (!rest.some((c) => c.kind === 'free'))
        result.push({ title: 'OpenCode Free', kind: 'free', detail: FREE_WARNING });
      if (consoleAvailable)
        result.push({ title: 'OpenCode 工作区 Key', kind: 'console', detail: accountCost });
      if (
        Object.keys(page.providers).some(
          (k) => !rest.some((c) => c.kind === 'provider' && c.provider === k),
        )
      )
        result.push({
          title: '官方提供商',
          kind: 'provider',
          detail: '提交给所选提供商。使用该服务的额度。',
        });
    }
    if (harness === 'opencode' || harness === 'dsh')
      result.push({
        title: '自定义服务',
        kind: 'custom',
        detail: '仅发送给你选择的已批准服务，按服务商规则计费。',
      });
  }
  return result;
}
