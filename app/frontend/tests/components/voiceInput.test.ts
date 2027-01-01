import { Blob as NodeBlob } from 'node:buffer';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { deferred, workspaceFixture } from '../workspaceFixture';
import { getActivePinia, setActivePinia } from 'pinia';
import { workspacePinia } from '../workspaceAccount';
import { voiceDeviceKey } from '@/remote/scope';
import { useAuthStore } from '@/stores/auth';
import { responseError } from '@/api/errors';
import { useBranchStore } from '@/stores/branch';
import { useRunStore } from '@/stores/run';
import { useSettingsStore } from '@/stores/settings';
import Composer from '@/components/workspace/Composer.vue';
import VoiceInputSettings from '@/components/settings/VoiceInputSettings.vue';
import { SpeechSegments } from '@/lib/speech/segments';
import { clearToasts, useToasts } from '@/lib/toast';
import * as audio from '@/lib/speech/capture';

const workspace = workspaceFixture();
enableAutoUnmount(afterEach);
const mic = '.voice-mic';
const harness = '[data-testid="composer-harness"]';
const ready = { state: 'ready' as const, received: 3, total: 3 };
let frame: (samples: Int16Array) => void;

beforeEach(() => {
  vi.spyOn(useAuthStore().client, 'speechModel').mockResolvedValue(ready);
});

function mockSpeech() {
  useSettingsStore().speechModel = ready;
  const capture = vi.spyOn(audio, 'capture').mockImplementation(async (_signal, next) => {
    frame = next;
    return async () => {};
  });
  const transcribe = vi
    .spyOn(useAuthStore().client, 'transcribe')
    .mockResolvedValue({ text: '句子。' });
  return { capture, transcribe };
}

function start() {
  const { capture, transcribe } = mockSpeech();
  const view = mount(Composer, { props: { homeProjectId: 'one' }, attachTo: document.body });
  const input = view.get('textarea');
  return { view, input, transcribe, capture, button: view.get(mic) };
}

function sentence() {
  for (let i = 0; i < 20; i++) frame(new Int16Array(800).fill(3000));
  for (let i = 0; i < 11; i++) frame(new Int16Array(800));
}

it.each([true, false])('VO-02 首屏按账号预载麦克风 %s，无需等待提问设置或另查模型', async (enabled) => {
  const settings = useSettingsStore();
  await settings.savePreferences({ voice_input: enabled });
  settings.resetBackendCache();
  const api = workspace.mock.api;
  const list = api.listProjects;
  vi.spyOn(api, 'listProjects').mockImplementation(async (state) => {
    const data = await list(state);
    return { ...data, voice: { ...data.voice!, ready: true, enabled } };
  });
  const gate = deferred<void>();
  const capabilities = api.getAccountCapabilities;
  vi.spyOn(api, 'getAccountCapabilities').mockImplementation(async () => {
    await gate.promise;
    return capabilities();
  });
  const { app } = await workspace.open('/app');
  expect(settings.isInitialized).toBe(false);
  expect(app.get('[data-testid="composer-section"]').find(mic).exists()).toBe(enabled);
  gate.resolve();
  await flushPromises();
  expect(app.find(mic).exists()).toBe(enabled);
  expect(useAuthStore().client.speechModel).not.toHaveBeenCalled();
});

it('VO-02 公网入口即使有已安装状态也不显示语音或读取模型', async () => {
  const auth = useAuthStore();
  auth.view = { ...auth.view!, entry: 'public' };
  useSettingsStore().speechModel = ready;
  const settings = mount(VoiceInputSettings, { props: { admin: true } });
  const view = mount(Composer, { props: { homeProjectId: 'one' } });
  await flushPromises();
  expect(settings.text()).toBe('');
  expect(view.find(mic).exists()).toBe(false);
  expect(view.find('.voice-touch').exists()).toBe(false);
  expect(auth.client.speechModel).not.toHaveBeenCalled();
});

it('VO-02 远端工作区只调用操作端模型，识别文字写入目标草稿', async () => {
  const target = getActivePinia()!;
  const remote = useAuthStore();
  remote.view = { ...remote.view!, entry: 'public' };
  const remoteTranscribe = vi.spyOn(remote.client, 'transcribe');
  const local = workspacePinia();
  setActivePinia(local);
  const device = useSettingsStore(local);
  const client = useAuthStore(local).client;
  vi.spyOn(client, 'speechModel').mockResolvedValue(ready);
  const transcribe = vi.spyOn(client, 'transcribe').mockResolvedValue({ text: '本机识别' });
  setActivePinia(target);
  useSettingsStore().speechModel = ready;
  vi.spyOn(audio, 'capture').mockImplementation(async (_signal, next) => {
    frame = next;
    return async () => {};
  });
  const view = mount(Composer, {
    props: { homeProjectId: 'one' },
    global: { provide: { [voiceDeviceKey]: local } },
  });
  expect(view.find(mic).exists()).toBe(false);
  device.speechModel = ready;
  await flushPromises();
  await view.get(mic).trigger('click');
  await flushPromises();
  sentence();
  await view.get('[aria-label="完成录音"]').trigger('click');
  await flushPromises();
  expect(view.get('textarea').element.value).toBe('本机识别');
  expect(transcribe).toHaveBeenCalledOnce();
  expect(remoteTranscribe).not.toHaveBeenCalled();
  expect(remote.client.speechModel).not.toHaveBeenCalled();
});

it('VO-02 下载完成后无需打开设置', async () => {
  const api = workspace.mock.api;
  const list = api.listProjects;
  vi.spyOn(api, 'listProjects').mockImplementation(async (state) => ({
    ...await list(state),
    voice: { ready: false, enabled: false, downloading: true, settings_revision: 2 },
  }));
  vi.mocked(useAuthStore().client.speechModel).mockResolvedValueOnce({
    state: 'downloading', received: 1, total: 3,
  });
  vi.useFakeTimers();
  const { app } = await workspace.open('/app');
  expect(app.find(mic).exists()).toBe(false);
  await vi.advanceTimersByTimeAsync(1000);
  await flushPromises();
  expect(app.find(mic).exists()).toBe(true);
  expect(useSettingsStore().accountSettings?.voice_input).toBeNull();
});

it('VO-02 语音模型就绪后才显示启用开关，移除模型后再次隐藏', async () => {
  const settings = useSettingsStore();
  const missing = { state: 'missing' as const, received: 0, total: 3 };
  vi.mocked(useAuthStore().client.speechModel).mockResolvedValueOnce(missing);
  const view = mount(VoiceInputSettings, { props: { admin: true } });
  expect(view.find('[role=switch]').exists()).toBe(false);
  await flushPromises();
  expect(view.find('[role=switch]').exists()).toBe(false);
  expect(view.text()).toContain('下载模型');

  settings.speechModel = { ...ready, state: 'downloading' };
  await flushPromises();
  expect(view.find('progress').exists()).toBe(true);
  expect(view.find('[role=switch]').exists()).toBe(false);

  settings.speechModel = ready;
  await flushPromises();
  expect(view.text()).toContain('启用语音输入');
  expect(view.get('[role=switch]').attributes('aria-label')).toBe('启用语音输入');

  await settings.savePreferences({ voice_input: true });
  settings.speechModel = missing;
  await flushPromises();
  expect(settings.voiceEnabled).toBe(false);
  expect(view.find('[role=switch]').exists()).toBe(false);
});

it('VO-02 仅管理员能操作共享模型，个人开关可独立保存和恢复', async () => {
  const settings = useSettingsStore();
  const view = mount(VoiceInputSettings, { props: { admin: false } });
  expect(settings.voiceEnabled).toBe(false);
  await flushPromises();
  expect(settings.voiceEnabled).toBe(true);
  expect(view.findAll('[role=switch]')).toHaveLength(1);
  await view.get('[role=switch]').trigger('click');
  await flushPromises();
  expect(settings.accountSettings?.voice_input).toBe(false);
  settings.resetBackendCache();
  await settings.init();
  settings.speechModel = ready;
  await flushPromises();
  expect(settings.voiceEnabled).toBe(false);
  await view.get('[role=switch]').trigger('click');
  await flushPromises();
  expect(settings.accountSettings?.voice_input).toBe(true);
  expect(view.findAll('button:not([role=switch])')).toHaveLength(0);
  await view.setProps({ admin: true });
  await view.get('button:not([role=switch])').trigger('click');
  expect(document.querySelector('[role=dialog]')).toBeTruthy();
  expect(useAuthStore().client.speechModel).toHaveBeenCalledTimes(1);
});

it('SC-11 侧聊共用语音输入和加号工具，独立听写和发送，不提供会话引用', async () => {
  const { app } = await workspace.open();
  mockSpeech();
  const main = app.get<HTMLTextAreaElement>('textarea[aria-label="输入问题"]');
  await main.setValue('/btw');
  await main.trigger('keydown', { key: 'Enter' });
  const side = () => app.get('section[aria-label="侧边聊天"]');
  await vi.waitFor(() => expect(side().get(mic).attributes('disabled')).toBeUndefined());
  await main.setValue('主聊草稿');
  expect(side().find('[aria-label="引用会话"]').exists()).toBe(false);
  expect(side().find('[data-testid="composer-send-button"]').exists()).toBe(false);
  await side().get('[data-testid="composer-toggle"]').trigger('click');
  await flushPromises();
  const menu = document.querySelector('[data-testid="composer-tools"]')!;
  expect(menu.textContent).not.toContain('引用会话');
  expect(menu.querySelector('[data-testid="composer-attach-button"]')).toBeTruthy();
  await side().get(mic).trigger('click');
  await flushPromises();
  expect(app.get('[data-testid="composer-section"] ' + mic).attributes('disabled')).toBeDefined();
  sentence();
  await side().get('[aria-label="完成录音"]').trigger('click');
  await flushPromises();
  const input = side().get<HTMLTextAreaElement>('textarea[aria-label="侧聊输入框"]');
  expect(input.element.value).toBe('句子。');
  await input.trigger('keydown', { key: 'Enter' });
  await vi.waitFor(() => expect(side().text()).toContain('这是一条独立的侧聊回答'));
  expect(main.element.value).toBe('主聊草稿');
});

it('VO-03 静音仅作中性提示，识别失败仍警告，两者均保留草稿', async () => {
  const { input, button, transcribe } = start();
  await input.setValue('原文');
  transcribe.mockResolvedValueOnce({ text: '' }).mockRejectedValueOnce(new Error());
  try {
    for (const variant of ['neutral', 'warning']) {
      clearToasts();
      await button.trigger('click');
      await flushPromises();
      frame(new Int16Array(800));
      await button.trigger('click');
      await flushPromises();
      expect(useToasts().items).toMatchObject([{ variant }]);
      expect(input.element.value).toBe('原文');
    }
  } finally {
    clearToasts();
  }
});

it('VO-03 分段预览不写草稿，收尾只插入一次，转写期间不能误发', async () => {
  const { input, button, view, transcribe } = start();
  const original = view.get(harness).attributes('aria-label');
  await input.setValue('开头结尾');
  input.element.setSelectionRange(2, 2);
  await button.trigger('click');
  await flushPromises();
  sentence();
  await flushPromises();
  expect(view.get('[data-voice-active]').text()).toContain('句子。');
  expect(view.text()).not.toContain('松手填入');
  expect(view.find(harness).exists()).toBe(false);
  expect(input.element.value).toBe('开头结尾');
  expect(view.find('[data-testid=composer-send-button]').exists()).toBe(false);
  expect(view.find('[data-testid=composer-toggle]').exists()).toBe(false);
  frame(new Int16Array(800).fill(4000));
  await view.get('[aria-label="完成录音"]').trigger('click');
  await flushPromises();
  expect(transcribe).toHaveBeenCalledTimes(2);
  expect(input.element.value).toBe('开头句子。句子。结尾');
  expect(input.element.selectionStart).toBe(8);
  expect(view.get(harness).attributes('aria-label')).toBe(original);
});

it('VO-03 左侧取消丢弃转写并恢复加号和草稿', async () => {
  const { input, button, view, capture } = start();
  await input.setValue('原文');
  await button.trigger('click');
  await flushPromises();
  sentence();
  await flushPromises();
  await view.get('.composer-left [aria-label="取消录音"]').trigger('click');
  expect(capture.mock.calls[0][0].aborted).toBe(true);
  expect(input.element.value).toBe('原文');
  expect(view.find('[data-voice-active]').exists()).toBe(false);
  expect(view.find('[data-testid=composer-toggle]').exists()).toBe(true);
});

it('VO-03 录音中单独显示停止生成，完成录音不会停止回答', async () => {
  const runs = useRunStore();
  vi.spyOn(runs, 'stoppingRun').mockReturnValue('run');
  const cancelRun = vi.spyOn(runs, 'cancelRun');
  const { button, view } = start();
  await button.trigger('click');
  await flushPromises();
  expect(view.get('[data-testid=composer-stop-button]').text()).toBe('停止生成');
  sentence();
  await view.get('.composer-right [aria-label="完成录音"]').trigger('click');
  await flushPromises();
  expect(cancelRun).not.toHaveBeenCalled();
  expect(view.find('[data-voice-active]').exists()).toBe(false);
});

it('VO-04 空框短按松手聚焦，已聚焦、有文字或关闭语音时交还原生输入', async () => {
  const { input, capture, view } = start();
  const layer = view.get('.voice-touch');
  const touch = { button: 0, pointerId: 1, pointerType: 'touch' };
  await layer.trigger('pointerdown', touch);
  expect(document.activeElement).not.toBe(input.element);
  await layer.trigger('pointerup', touch);
  expect(document.activeElement).toBe(input.element);
  expect(view.find('.voice-touch').exists()).toBe(false);
  await input.setValue('已有文字');
  input.element.blur();
  await flushPromises();
  expect(view.find('.voice-touch').exists()).toBe(false);
  await input.setValue('');
  expect(view.find('.voice-touch').exists()).toBe(true);
  await useSettingsStore().savePreferences({ voice_input: false });
  await flushPromises();
  expect(view.find('.voice-touch').exists()).toBe(false);
  expect(capture).not.toHaveBeenCalled();
});

it('VO-04 空框长按从按下到转写完成都不聚焦，手势中途聚焦则取消判定', async () => {
  const { input, capture, view } = start();
  vi.useFakeTimers();
  const touch = { button: 0, pointerId: 2, pointerType: 'touch', clientX: 50, clientY: 140 };
  await view.get('.voice-touch').trigger('pointerdown', touch);
  input.element.focus();
  await vi.advanceTimersByTimeAsync(360);
  expect(capture).not.toHaveBeenCalled();
  input.element.blur();
  await flushPromises();
  const layer = view.get('.voice-touch');
  await layer.trigger('pointerdown', touch);
  await vi.advanceTimersByTimeAsync(360);
  expect(capture).toHaveBeenCalledOnce();
  expect(document.activeElement).not.toBe(input.element);
  sentence();
  await layer.trigger('pointerup', touch);
  await flushPromises();
  expect(input.element.value).toBe('句子。');
  expect(document.activeElement).not.toBe(input.element);
});

it('VO-04 右滑松手等待完整转写，只提交一次，滑回则仅填入', async () => {
  const { input, view, button, transcribe } = start();
  const store = useBranchStore();
  const send = vi.spyOn(store, 'beginSession').mockResolvedValue(undefined);
  vi.useFakeTimers();
  const touch = { button: 0, pointerId: 4, pointerType: 'touch', clientX: 50, clientY: 140 };
  const right = { ...touch, clientX: 120 };
  const layer = view.get('.voice-touch');
  await layer.trigger('pointerdown', touch);
  await vi.advanceTimersByTimeAsync(360);
  sentence();
  await layer.trigger('pointermove', right);
  expect(view.text()).toContain('松开发送');
  await layer.trigger('pointermove', touch);
  await layer.trigger('pointerup', touch);
  await flushPromises();
  expect(input.element.value).toBe('句子。');
  expect(send).not.toHaveBeenCalled();

  const pending = deferred<{ text: string }>();
  transcribe.mockReturnValueOnce(pending.promise);
  const edge = { ...touch, clientX: window.innerWidth - 40 };
  const end = { ...edge, clientX: edge.clientX + 32 };
  await button.trigger('pointerdown', edge);
  await vi.advanceTimersByTimeAsync(360);
  sentence();
  await button.trigger('pointermove', { ...edge, clientX: edge.clientX + 15 });
  expect(view.text()).not.toContain('松开发送');
  await button.trigger('pointermove', end);
  expect(view.text()).toContain('松开发送');
  await button.trigger('pointerup', end);
  await button.trigger('lostpointercapture', end);
  expect(send).not.toHaveBeenCalled();
  pending.resolve({ text: '补充。' });
  await flushPromises();
  expect(send).toHaveBeenCalledOnce();
  expect(store.homeDrafts.one.text).toBe('句子。补充。');
});

it.each(['部分失败', '改稿', '中断'])('VO-04 右滑遇到%s不提交', async (scenario) => {
  const { input, view, transcribe } = start();
  const send = vi.spyOn(useBranchStore(), 'beginSession').mockResolvedValue(undefined);
  vi.useFakeTimers();
  const touch = { button: 0, pointerId: 5, pointerType: 'touch', clientX: 40, clientY: 160 };
  const right = { ...touch, clientX: 120 };
  const layer = view.get('.voice-touch');
  await layer.trigger('pointerdown', touch);
  await vi.advanceTimersByTimeAsync(360);
  sentence();
  await flushPromises();
  const pending = deferred<{ text: string }>();
  transcribe.mockReturnValueOnce(pending.promise);
  frame(new Int16Array(800).fill(4000));
  await layer.trigger('pointermove', right);
  await layer.trigger(scenario === '中断' ? 'pointercancel' : 'pointerup', right);
  await flushPromises();
  if (scenario === '改稿') await input.setValue('编辑');
  if (scenario === '部分失败') pending.reject(new Error());
  else pending.resolve({ text: '补充。' });
  await flushPromises();
  expect(send).not.toHaveBeenCalled();
  expect(input.element.value).toBe(
    scenario === '中断' ? '' : scenario === '改稿' ? '编辑句子。补充。' : '句子。',
  );
});

it('VO-04 长按上滑放弃，释放后不会被合成点击重启', async () => {
  const { input, button, capture, transcribe, view } = start();
  vi.useFakeTimers();
  const e = { button: 0, pointerId: 3, clientX: 20, clientY: 140 };
  await button.trigger('pointerdown', e);
  await vi.advanceTimersByTimeAsync(360);
  expect(view.find(harness).exists()).toBe(false);
  const status = view.get('.composer-recording [role="status"]');
  expect(status.classes()).toContain('sr-only');
  expect(view.text()).toContain('松手填入');
  sentence();
  await button.trigger('pointermove', { ...e, clientY: 60 });
  expect(view.text()).toContain('松开取消');
  expect(view.text()).not.toContain('松手填入');
  await button.trigger('pointerup', { ...e, clientY: 60 });
  expect(view.text()).not.toContain('松开取消');
  await button.trigger('click', { detail: 1 });
  expect(capture).toHaveBeenCalledTimes(1);
  expect(view.find(harness).exists()).toBe(true);
  expect(capture.mock.calls[0][0].aborted).toBe(true);
  expect(transcribe.mock.calls[0][1].aborted).toBe(true);
  expect(input.element.value).toBe('');
});

it('VO-05 录音中分段上传并预览，保留等待期间的编辑，切换项目丢弃迟到结果', async () => {
  const { input, button, view, transcribe } = start();
  await button.trigger('click');
  await flushPromises();
  sentence();
  await input.setValue('编辑');
  await flushPromises();
  expect(transcribe).toHaveBeenCalledTimes(1);
  expect(view.get('[data-voice-active]').text()).toContain('句子。');
  await button.trigger('click');
  await flushPromises();
  expect(input.element.value).toBe('编辑句子。');
  const pending = deferred<{ text: string }>();
  transcribe.mockReturnValueOnce(pending.promise);
  await button.trigger('click');
  await flushPromises();
  sentence();
  await button.trigger('click');
  await flushPromises();
  await view.setProps({ homeProjectId: 'other' });
  pending.resolve({ text: '旧结果' });
  await flushPromises();
  expect(input.element.value).toBe('');
  expect(transcribe.mock.calls[1][1].aborted).toBe(true);
});

it('VO-04 取消后授权才返回也立即释放麦克风', async () => {
  const pending = deferred<MediaStream>();
  const stop = vi.fn();
  const close = vi.fn().mockResolvedValue(undefined);
  vi.stubGlobal(
    'AudioContext',
    class {
      resume = async () => {};
      audioWorklet = { addModule: async () => {} };
      close = close;
    },
  );
  vi.stubGlobal('AudioWorkletNode', class {});
  vi.stubGlobal('navigator', { mediaDevices: { getUserMedia: () => pending.promise } });
  try {
    const controller = new AbortController();
    const work = audio.capture(controller.signal, vi.fn(), vi.fn());
    controller.abort();
    pending.resolve({ getTracks: () => [{ stop }] } as unknown as MediaStream);
    await expect(work).rejects.toMatchObject({ name: 'AbortError' });
    expect(stop).toHaveBeenCalled();
    expect(close).toHaveBeenCalled();
  } finally {
    vi.unstubAllGlobals();
  }
});

it('VO-04 首次长按先取得麦克风，音频启动挂起时改用原生录音，松手后解析', async () => {
  vi.useFakeTimers();
  const permission = deferred<MediaStream>();
  const stop = vi.fn();
  const resume = vi.fn(() => new Promise<void>(() => {}));
  const close = vi.fn(async () => {});
  const track = { addEventListener: vi.fn(), stop };
  const frame = vi.fn();
  const nativeStart = vi.fn();
  vi.stubGlobal('Blob', NodeBlob);
  vi.stubGlobal('navigator', { mediaDevices: { getUserMedia: () => permission.promise } });
  vi.stubGlobal(
    'AudioContext',
    class {
      resume = resume;
      close = close;
    },
  );
  vi.stubGlobal('AudioWorkletNode', class {});
  vi.stubGlobal(
    'MediaRecorder',
    class {
      start = nativeStart;
      ondataavailable?: (event: { data: Blob }) => void;
      onstop?: () => void;
      state = 'recording';
      stop() {
        this.state = 'inactive';
        this.ondataavailable?.({ data: new Blob(['audio']) });
        this.onstop?.();
      }
    },
  );
  vi.stubGlobal(
    'OfflineAudioContext',
    class {
      async decodeAudioData() {
        return {
          numberOfChannels: 1,
          length: 801,
          getChannelData: () => new Float32Array(801).fill(0.5),
        };
      }
    },
  );
  try {
    const pending = audio.capture(new AbortController().signal, frame, vi.fn(), true);
    expect(resume).not.toHaveBeenCalled();
    permission.resolve({
      getTracks: () => [track],
      getAudioTracks: () => [track],
    } as unknown as MediaStream);
    await vi.advanceTimersByTimeAsync(1000);
    const finish = await pending;
    expect(resume).toHaveBeenCalledOnce();
    expect(close).toHaveBeenCalledOnce();
    expect(nativeStart).toHaveBeenCalledOnce();
    expect(frame).not.toHaveBeenCalled();
    await finish();
    expect(stop).toHaveBeenCalledOnce();
    expect(frame.mock.calls.map(([data]) => data.length)).toEqual([800, 1]);
    expect(frame.mock.calls[0][0][0]).toBe(16384);
  } finally {
    vi.unstubAllGlobals();
  }
});

it('VO-04 麦克风授权无响应时结束等待，迟到的轨道立即关闭', async () => {
  vi.useFakeTimers();
  const permission = deferred<MediaStream>();
  const stop = vi.fn();
  vi.stubGlobal('navigator', { mediaDevices: { getUserMedia: () => permission.promise } });
  try {
    const pending = audio.capture(new AbortController().signal, vi.fn(), vi.fn(), true);
    const failure = expect(pending).rejects.toBeInstanceOf(audio.CaptureError);
    await vi.advanceTimersByTimeAsync(16000);
    await failure;
    permission.resolve({ getTracks: () => [{ stop }] } as unknown as MediaStream);
    await flushPromises();
    expect(stop).toHaveBeenCalledOnce();
  } finally {
    vi.unstubAllGlobals();
  }
});

it('VO-05 首次转写网络中断，复核后仅重试原音频一次且只写入一次', async () => {
  const { button, input, transcribe } = start();
  const auth = useAuthStore();
  transcribe.mockImplementationOnce(async () => {
    auth.masked = true;
    throw responseError(0);
  });
  await button.trigger('click');
  await flushPromises();
  frame(new Int16Array(800).fill(1000));
  await button.trigger('click');
  await flushPromises();
  expect(transcribe).toHaveBeenCalledOnce();
  expect(input.element.value).toBe('');
  auth.masked = false;
  await flushPromises();
  expect(transcribe).toHaveBeenCalledTimes(2);
  expect(transcribe.mock.calls[0][0]).toBe(transcribe.mock.calls[1][0]);
  expect(input.element.value).toBe('句子。');
});

it('VO-05 自动恢复期间取消不会再次上传，明确拒绝不重试', async () => {
  const { button, view, transcribe, input } = start();
  vi.useFakeTimers();
  transcribe.mockRejectedValueOnce(responseError(503)).mockRejectedValueOnce(responseError(403));
  await button.trigger('click');
  await flushPromises();
  sentence();
  await flushPromises();
  await view.get('[aria-label="取消录音"]').trigger('click');
  await vi.advanceTimersByTimeAsync(1000);
  expect(transcribe).toHaveBeenCalledOnce();
  await button.trigger('click');
  await flushPromises();
  sentence();
  await vi.advanceTimersByTimeAsync(1000);
  expect(transcribe).toHaveBeenCalledTimes(2);
  expect(input.element.value).toBe('');
});

it('VO-05 Opus 按原采样数和包长封装', async () => {
  const { button, transcribe } = start();
  vi.mocked(useAuthStore().client.speechModel).mockResolvedValueOnce({
    ...ready,
    transport: 'segments-v2',
  });
  vi.stubGlobal(
    'AudioData',
    class {
      close() {}
    },
  );
  vi.stubGlobal(
    'AudioEncoder',
    class {
      constructor(private readonly callbacks: AudioEncoderInit) {}
      configure() {}
      encode() {}
      async flush() {
        this.callbacks.output({
          byteLength: 3,
          copyTo: (dest: Uint8Array) => dest.set([248, 255, 254]),
        } as EncodedAudioChunk);
      }
      close() {}
    },
  );
  try {
    await button.trigger('click');
    await flushPromises();
    frame(new Int16Array(200));
    await button.trigger('click');
    await flushPromises();
    const [body, , opus] = transcribe.mock.calls[0];
    expect(opus).toBe(true);
    expect([...new Uint8Array(body)]).toEqual([200, 0, 0, 0, 3, 0, 248, 255, 254]);
  } finally {
    vi.unstubAllGlobals();
  }
});

it.each([true, false])(
  'VO-05 新服务并行上传，旧服务串行，始终按录音顺序收尾 %s',
  async (parallel) => {
    const { input, button, view, transcribe } = start();
    if (parallel)
      vi.mocked(useAuthStore().client.speechModel).mockResolvedValueOnce({
        ...ready,
        transport: 'segments-v2',
      });
    const first = deferred<{ text: string }>();
    transcribe.mockReturnValueOnce(first.promise).mockResolvedValueOnce({ text: '二' });
    await button.trigger('click');
    await flushPromises();
    sentence();
    sentence();
    sentence();
    await flushPromises();
    expect(transcribe).toHaveBeenCalledTimes(parallel ? 2 : 1);
    expect(transcribe.mock.calls[0][2]).toBe(false);
    expect(view.get('[data-voice-active]').text()).not.toContain('二');
    await button.trigger('click');
    await flushPromises();
    expect(input.element.value).toBe('');
    first.resolve({ text: '一' });
    await flushPromises();
    expect(input.element.value).toBe('一二句子。');
    expect(transcribe).toHaveBeenCalledTimes(3);
  },
);

it('VO-05 后段先失败时保留在途前文，不再上传后续段', async () => {
  const { input, button, transcribe } = start();
  vi.mocked(useAuthStore().client.speechModel).mockResolvedValueOnce({
    ...ready,
    transport: 'segments-v2',
  });
  const first = deferred<{ text: string }>();
  transcribe.mockReturnValueOnce(first.promise).mockRejectedValueOnce(responseError(403));
  await button.trigger('click');
  await flushPromises();
  sentence();
  sentence();
  sentence();
  await flushPromises();
  first.resolve({ text: '前文' });
  await flushPromises();
  expect(transcribe).toHaveBeenCalledTimes(2);
  expect(input.element.value).toBe('前文');
  clearToasts();
});

it('VO-05 持续讲话按硬上限切段，保留最后的不完整帧并输出小端 PCM', () => {
  const chunks: ArrayBuffer[] = [];
  const queue = new SpeechSegments((chunk) => chunks.push(chunk));
  for (let i = 0; i < 160; i++) queue.add(new Int16Array(800).fill(3000));
  expect(chunks[0].byteLength).toBe(8 * 32000);
  queue.add(Int16Array.of(-2, 255));
  queue.flush();
  queue.flush();
  expect(chunks).toHaveLength(2);
  expect([...new Uint8Array(chunks[1])]).toEqual([254, 255, 255, 0]);
});

it('VO-05 复核设备时暂存采样，部分失败保留前文，取消后不再上传', async () => {
  const { input, button, transcribe } = start();
  const auth = useAuthStore();
  await button.trigger('click');
  await flushPromises();
  auth.masked = true;
  sentence();
  await flushPromises();
  expect(transcribe).not.toHaveBeenCalled();
  auth.masked = false;
  await flushPromises();
  transcribe.mockRejectedValueOnce(new Error());
  sentence();
  await flushPromises();
  expect(input.element.value).toBe('句子。');
  await button.trigger('click');
  await flushPromises();
  auth.masked = true;
  sentence();
  await flushPromises();
  window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
  auth.masked = false;
  await flushPromises();
  expect(transcribe).toHaveBeenCalledTimes(2);
});

it('VO-03 登录设备变化停止录音，另一面板不能同时占用麦克风', async () => {
  const { view, button, capture, transcribe } = start();
  const other = mount(Composer, { props: { homeProjectId: 'two' } });
  await button.trigger('click');
  await flushPromises();
  expect(other.get(mic).attributes('disabled')).toBeDefined();
  useAuthStore().view = null;
  await flushPromises();
  expect(capture.mock.calls[0][0].aborted).toBe(true);
  expect(transcribe).not.toHaveBeenCalled();
  expect(view.find(mic).exists()).toBe(false);
});

it('VO-03 收尾无进展保留前文，迟到结果不再写入', async () => {
  const { input, button, transcribe, view } = start();
  const pending = deferred<{ text: string }>();
  vi.useFakeTimers();
  try {
    await button.trigger('click');
    await flushPromises();
    sentence();
    await flushPromises();
    transcribe.mockReturnValueOnce(pending.promise);
    frame(new Int16Array(800).fill(4000));
    await button.trigger('click');
    await flushPromises();
    await vi.advanceTimersByTimeAsync(45_000);
    expect(view.find('[data-voice-active]').exists()).toBe(false);
    expect(transcribe.mock.calls[1]![1].aborted).toBe(true);
    pending.resolve({ text: '迟到' });
    await flushPromises();
    expect(input.element.value).toBe('句子。');
  } finally {
    vi.useRealTimers();
    clearToasts();
  }
});
