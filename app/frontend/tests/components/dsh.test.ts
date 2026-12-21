import { flushPromises, mount } from '@vue/test-utils';
import { expect, it, vi } from 'vitest';
import { button, legacyHarness } from '../legacyHarness';
import DshSettings from '@/components/modals/dsh/DshSettings.vue';
import { useRunStore } from '@/stores';

const fixture = legacyHarness('dsh', DshSettings);

it('点击才预览导入，确认后按连接启用、停用和断开', async () => {
  const { server, all, shown } = fixture();
  const preview = vi.spyOn(server.api, 'dshImports');
  const p = mount(DshSettings);
  try {
    await flushPromises();
    await button(p, '使用已有程序').trigger('click');
    await flushPromises();
    expect(p.text()).not.toContain('免密码');
    expect(preview).not.toHaveBeenCalled();
    await button(p, '从本机导入').trigger('click');
    await flushPromises();
    expect(preview).toHaveBeenCalledOnce();
    expect(p.text()).toContain('本机示例');
    expect(all()).toHaveLength(0);
    await button(p, '添加').trigger('click');
    await flushPromises();
    expect(shown()[0].native_id).toBe('example');
    await p.get('[data-section="connection"] input[type=checkbox]').setValue(false);
    await flushPromises();
    expect(shown()).toHaveLength(0);
    await button(p, '断开').trigger('click');
    await button(p, '确认断开').trigger('click');
    await flushPromises();
    expect(p.text()).not.toContain('本机示例');
  } finally {
    p.unmount();
  }
});
it('自定义地址预览与协议一致，切换表单清空密钥，登录需要核对身份', async () => {
  const { server, settings, connect, all } = fixture();
  await connect();
  const p = mount(DshSettings);
  try {
    await flushPromises();
    await button(p, '自定义连接').trigger('click');
    await p.get('[aria-label="接口类型"]').setValue('anthropic_messages');
    await p.get('[aria-label="基础地址"]').setValue('http://localhost:1234');
    expect(p.text()).toContain('http://localhost:1234/v1/messages');
    await p.get('[aria-label="连接名称"]').setValue('自建');
    await p.get('[aria-label="模型 ID"]').setValue('local-test');
    await p.get('[aria-label="API Key"]').setValue('test-value-only');
    await p.get('form').trigger('submit');
    await flushPromises();
    expect(all()[2].native_id).toBe('local-test');
    expect(JSON.stringify([settings.$state, localStorage, server.state, p.text()])).not.toContain(
      'test-value-only',
    );
    await button(p, '登录 DeepSeek 账号').trigger('click');
    await p.get('[aria-label="连接名称"]').setValue('新账号');
    await p.get('form').trigger('submit');
    await flushPromises();
    expect(p.text()).toContain('d***o@example.test');
    expect(all()).toHaveLength(3);
    await button(p, '确认添加').trigger('click');
    await flushPromises();
    expect(all()).toHaveLength(5);
  } finally {
    p.unmount();
  }
});
it('流式正文被更正后不重复追加，完成后忽略迟到的更正', async () => {
  const { server } = fixture();
  const runs = useRunStore();
  runs.initWs();
  const ids = { branch_id: 'b-ast', run_id: 'dsh-task' };
  try {
    runs.syncSubscriptions([ids.branch_id]);
    await vi.waitFor(() => expect(runs.wsState).toBe('connected'));
    await new Promise((resolve) => setTimeout(resolve, 40));
    runs.applyRunSnapshot({
      ...ids,
      message_id: 'm',
      answer_version_id: 'v',
      seq: 1,
      status: 'running',
      visible_status: 'running',
      text: '预览',
      completed_version_id: null,
      pending_approval: null,
      error: null,
      model: 'example',
      effort: null,
      updated_at: 'now',
    });
    server.emitRawWsEvent({ ...ids, type: 'run.replace', seq: 2, text: '核对后' });
    server.emitRawWsEvent({ ...ids, type: 'run.delta', seq: 3, delta: '正文' });
    server.emitRawWsEvent({ ...ids, type: 'run.replace', seq: 2, text: '旧值' });
    const current = () => runs.runsById[ids.run_id];
    expect(current().text).toBe('核对后正文');
    current().status = 'completed';
    current().visible_status = 'completed';
    server.emitRawWsEvent({ ...ids, type: 'run.replace', seq: 4, text: '旧值' });
    expect(current().text).toBe('核对后正文');
  } finally {
    runs.disposeWs();
  }
});
