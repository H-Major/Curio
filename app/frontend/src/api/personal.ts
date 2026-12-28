import type {
  HarnessFeatures,
  ModelSlice,
  ConnectionModel,
  PersonalConnection,
  PersonalPage,
} from '@/types/api';
import { pathId } from './admin';

import { isAdapter, formFor, supportsMethod, type NewConnection } from '@/lib/personal';
type Target = Pick<PersonalConnection, 'id' | 'revision'>;
export type Verification = { text: boolean; read: boolean; search: boolean; read_search: boolean };
type Options = { method: 'POST' | 'PATCH' | 'DELETE'; revision?: number; body?: object };
type Request = <T = PersonalPage>(path: string, options?: Options) => Promise<T>;

// The caller captures an immutable session and a provider. Only explicitly
// selected fields are serialized. Never forward a previous key or an address.
export class PersonalClient {
  private readonly base: string;
  readonly form;
  constructor(
    readonly harness: string,
    private readonly request: Request,
    readonly features?: HarnessFeatures,
  ) {
    if (!isAdapter(harness) && !features) throw new TypeError('未知 Harness');
    this.base = '/connection/' + pathId(harness);
    this.form = formFor(harness);
  }

  check() {
    return this.request(this.base + '/check', {
      method: 'POST',
      body: {},
    });
  }

  private path(target: Target) {
    return this.base + '/connections/' + pathId(target.id);
  }

  disconnect(target: Target) {
    return this.form.flow === 'device'
      ? this.request(this.base + '/logout', { method: 'POST', body: {}, revision: target.revision })
      : this.request(this.path(target), { method: 'DELETE', revision: target.revision });
  }

  models(target: Target, cursor: string) {
    return this.request<ModelSlice<ConnectionModel>>(this.base + '/models/query', {
      method: 'POST',
      body: { view: 'connection', connection_id: target.id, cursor },
    });
  }

  update(
    target: Target,
    change:
      | { enabled: boolean }
      | { alias: string }
      | { models: ConnectionModel[] }
      | { model_changes: { upsert: ConnectionModel[]; remove: string[] } },
  ) {
    const path = this.path(target);
    if (
      this.form.flow === 'device' ||
      (this.form.flow === 'provider' && !('enabled' in change)) ||
      (('models' in change || 'model_changes' in change) &&
        !['confirm', 'generic'].includes(this.form.flow))
    )
      throw new TypeError('不支持此项修改');
    const body =
      'enabled' in change
        ? { enabled: change.enabled }
        : 'alias' in change
          ? { alias: change.alias }
          : 'model_changes' in change
            ? {
                model_changes: {
                  upsert: models(change.model_changes.upsert),
                  remove: change.model_changes.remove,
                },
              }
            : { models: models(change.models) };
    return this.request(path + (this.form.flow === 'provider' ? '/activation' : ''), {
      method: 'PATCH',
      body,
      revision: target.revision,
    });
  }

  efforts(target: Target, model: string, efforts: string[] | null) {
    if (!(this.features?.edit_efforts ?? this.form.flow === 'provider'))
      throw new TypeError('这个模型不支持修改思考强度');
    return this.request(this.path(target) + '/efforts', {
      method: 'PATCH',
      body: { model, efforts },
      revision: target.revision,
    });
  }

  verify(target: Target, model: string, read: boolean, search: boolean) {
    if (!(this.features?.verify_tools ?? ['callback', 'confirm'].includes(this.form.flow)))
      throw new TypeError('暂不支持测试这个模型');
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
    if (this.features && !supportsMethod(this.features, input.kind))
      throw new TypeError('连接方式不可用');
    if (input.kind === 'login') {
      if (!isAdapter(this.harness)) throw new TypeError('登录方式不可用');
      if (this.form.flow === 'device')
        return submit(this.base + '/login/start', {
          replace_id,
          prefer_browser: input.prefer_browser || undefined,
        });
      if (this.form.flow === 'provider')
        return submit(this.base + '/login', { kind: 'console', alias, replace_id });
      return submit(this.base + '/login/start', { alias, replace_id });
    }
    if (this.form.flow === 'provider') {
      const path = this.base + '/connect';
      const data = { alias, replace_id, kind: input.kind };
      if (input.kind === 'free') return submit(path, data);
      if (input.kind === 'console') return submit(path, { ...data, key: input.key });
      if (input.kind === 'provider')
        return submit(path, { ...data, provider: input.provider, key: input.key });
      if (input.kind === 'custom' && input.models.length === 1)
        return submit(path, {
          ...data,
          ...('base_url' in input
            ? { base_url: input.base_url }
            : { endpoint_id: pathId(input.endpoint_id) }),
          model_id: input.models[0].id,
          key: input.key,
        });
    }
    const path = this.base + '/connections';
    if (
      (this.form.flow === 'callback' &&
        (input.kind === 'api_key' || input.kind === 'gemini_key')) ||
      (this.form.flow === 'device' && input.kind === 'api_key')
    )
      return submit(path, { alias, replace_id, key: input.key });
    if (this.form.flow === 'confirm' || this.form.flow === 'generic') {
      if (input.kind === 'api_key')
        return submit(path, { alias, replace_id, kind: input.kind, key: input.key });
      if (input.kind === 'custom')
        return submit(path, {
          alias,
          replace_id,
          kind: input.kind,
          ...('base_url' in input
            ? { base_url: input.base_url }
            : { endpoint_id: pathId(input.endpoint_id) }),
          protocol: input.protocol,
          models: models(input.models),
          key: input.key,
        });
    }
    throw new TypeError('连接方式不可用');
  }

  poll(login_id: string) {
    const id = pathId(login_id);
    return this.form.flow === 'device'
      ? this.request(this.base + '/login/status', { method: 'POST', body: { login_id: id } })
      : this.request(this.base + '?login_id=' + id);
  }

  complete(login_id: string, code?: string) {
    if (!['callback', 'confirm'].includes(this.form.flow)) throw new TypeError('无需填写授权码');
    return this.request(this.base + '/login/complete', {
      method: 'POST',
      body: {
        login_id: pathId(login_id),
        code: this.form.flow === 'callback' ? code : undefined,
      },
    });
  }

  cancel(login_id: string) {
    const id = pathId(login_id);
    return this.form.flow === 'device'
      ? this.request(this.base + '/login/cancel', { method: 'POST', body: { login_id: id } })
      : this.request(this.base + '/login?login_id=' + id, { method: 'DELETE' });
  }
}

function models(source: ConnectionModel[]) {
  return source.map(({ id, label, context_window }) => ({ id, label, context_window }));
}
