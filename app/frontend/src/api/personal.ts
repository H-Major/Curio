import type { ConnectionModel, PersonalConnection, PersonalPage } from '@/types/api';
import { pathId } from './admin';

import { isAdapter, type Adapter, type NewConnection } from '@/lib/personal';
type Target = Pick<PersonalConnection, 'id' | 'revision'>;
export type Verification = { text: boolean; read: boolean; search: boolean; read_search: boolean };
type Options = { method: 'POST' | 'PATCH' | 'DELETE'; revision?: number; body?: object };
type Request = <T = PersonalPage>(path: string, options?: Options) => Promise<T>;

// The caller captures an immutable session and a provider. Only explicitly
// selected fields are serialized. Never forward a previous key or an address.
export class PersonalClient {
  private readonly base: string;
  constructor(
    readonly harness: Adapter,
    private readonly request: Request,
  ) {
    if (!isAdapter(harness)) throw new TypeError('未知服务');
    this.base = '/connection/' + harness;
  }

  check() {
    return this.request(this.harness === 'codex' ? '/connection/check' : this.base + '/check', {
      method: 'POST',
      body: {},
    });
  }

  private path(target: Target) {
    return this.base + '/connections/' + pathId(target.id);
  }

  disconnect(target: Target) {
    return this.harness === 'codex'
      ? this.request('/connection/logout', { method: 'POST', body: {}, revision: target.revision })
      : this.request(this.path(target), { method: 'DELETE', revision: target.revision });
  }

  allowRemote(target: Target) {
    return this.request(this.path(target) + '/allow-remote', {
      method: 'POST',
      body: {},
      revision: target.revision,
    });
  }

  update(
    target: Target,
    change: { enabled: boolean } | { alias: string } | { models: ConnectionModel[] },
  ) {
    const path = this.path(target);
    if (
      this.harness === 'codex' ||
      (this.harness === 'opencode' && !('enabled' in change)) ||
      ('models' in change && this.harness !== 'dsh')
    )
      throw new TypeError('不支持此项修改');
    const body =
      'enabled' in change
        ? { enabled: change.enabled }
        : 'alias' in change
          ? { alias: change.alias }
          : { models: models(change.models) };
    return this.request(path + (this.harness === 'opencode' ? '/activation' : ''), {
      method: 'PATCH',
      body,
      revision: target.revision,
    });
  }

  efforts(target: Target, model: string, efforts: string[] | null) {
    if (this.harness !== 'opencode') throw new TypeError('不可修改档位');
    return this.request(this.path(target) + '/efforts', {
      method: 'PATCH',
      body: { model, efforts },
      revision: target.revision,
    });
  }

  verify(target: Target, model: string, read: boolean, search: boolean) {
    if (!['antigravity', 'dsh'].includes(this.harness)) throw new TypeError('暂不支持模型验证');
    return this.request<Verification>(this.base + '/models/verify', {
      method: 'POST',
      body: { model, read, search, confirmed: true },
      revision: target.revision,
    });
  }

  create(pageRevision: number, alias: string, input: NewConnection, replace?: Target) {
    const revision = replace?.revision ?? pageRevision;
    const replace_id = replace ? pathId(replace.id) : undefined;
    const submit = (url: string, body: object) =>
      this.request(url, { method: 'POST', revision, body });
    if (input.kind === 'login') {
      if (this.harness === 'codex') return submit('/connection/login/start', { replace_id });
      if (this.harness === 'opencode')
        return submit(this.base + '/login', { kind: 'console', alias, replace_id });
      return submit(this.base + '/login/start', { alias, replace_id });
    }
    if (this.harness === 'opencode') {
      const path = this.base + '/connect';
      const data = { alias, replace_id, kind: input.kind };
      if (input.kind === 'free') return submit(path, data);
      if (input.kind === 'console') return submit(path, { ...data, key: input.key });
      if (input.kind === 'provider')
        return submit(path, { ...data, provider: input.provider, key: input.key });
      if (input.kind === 'custom' && input.models.length === 1)
        return submit(path, {
          ...data,
          endpoint_id: pathId(input.endpoint_id),
          model_id: input.models[0].id,
          key: input.key,
        });
    }
    const path = this.base + '/connections';
    if (
      (this.harness === 'antigravity' && input.kind === 'gemini_key') ||
      (this.harness === 'codex' && input.kind === 'api_key')
    )
      return submit(path, { alias, replace_id, key: input.key });
    if (this.harness === 'dsh') {
      if (input.kind === 'api_key')
        return submit(path, { alias, replace_id, kind: input.kind, key: input.key });
      if (input.kind === 'custom')
        return submit(path, {
          alias,
          replace_id,
          kind: input.kind,
          endpoint_id: pathId(input.endpoint_id),
          protocol: input.protocol,
          models: models(input.models),
          key: input.key,
        });
    }
    throw new TypeError('连接方式不可用');
  }

  poll(login_id: string) {
    const id = pathId(login_id);
    return this.harness === 'codex'
      ? this.request('/connection/login/status', { method: 'POST', body: { login_id: id } })
      : this.request(this.base + '?login_id=' + id);
  }

  complete(login_id: string, code?: string) {
    if (!['antigravity', 'dsh'].includes(this.harness)) throw new TypeError('无需填写授权码');
    return this.request(this.base + '/login/complete', {
      method: 'POST',
      body: {
        login_id: pathId(login_id),
        code: this.harness === 'antigravity' ? code : undefined,
      },
    });
  }

  cancel(login_id: string) {
    const id = pathId(login_id);
    return this.harness === 'codex'
      ? this.request('/connection/login/cancel', { method: 'POST', body: { login_id: id } })
      : this.request(this.base + '/login?login_id=' + id, { method: 'DELETE' });
  }
}

function models(source: ConnectionModel[]) {
  return source.map(({ id, label, context_window }) => ({ id, label, context_window }));
}
