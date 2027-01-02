import { machineActive, voiceDeviceKey } from '@/remote/scope';
import { computed, inject, nextTick, onBeforeUnmount, ref, watch, type Ref } from 'vue';
import { useSettingsStore } from '@/stores/settings';
import { useAuthStore } from '@/stores/auth';
import { ApiError } from '@/api/errors';
import { pushToast } from '@/lib/toast';
import { capture, CaptureError } from '@/lib/speech/capture';
import { measureSpeech, SpeechPipeline } from '@/lib/speech/pipeline';
import { SpeechSegments } from '@/lib/speech/segments';
import { settingsVisibleKey } from './useSettingsNavigation';

const emptyLevels = () => Array<number>(24).fill(0);
const owner = ref<symbol>();
const voiceActive = computed(() => !!owner.value);
type Phase = 'idle' | 'starting' | 'recording' | 'finishing';
const missing = '语音模型尚未就绪，请在「设置 → 输入与语音」查看安装状态。';

interface Input {
  field: () => HTMLTextAreaElement | undefined;
  draft: Ref<string>;
  target: () => string;
  locked: () => boolean;
  composing: Ref<boolean>;
  activate: () => void;
  send: () => void;
}

function explain(error: unknown, transcribing = false) {
  if (error instanceof CaptureError) return error.message;
  if (error instanceof ApiError && error.status === 409) return missing;
  if (error instanceof ApiError && error.status === 429) return '语音识别正忙，请稍后再试。';
  if (transcribing) {
    if (error instanceof ApiError) {
      if (error.code === 'NETWORK_ERROR' || error.status === 502 || error.status === 504)
        return '无法连接本机语音服务，请确认本机 Curio 正在运行。';
      if (error.status === 401 || error.status === 403)
        return '登录状态已变化，请确认账号后再录音。';
      if (error.status === 503) return '语音识别服务暂时不可用，请稍后再试。';
    }
    return '录音转写失败，请重新录制。';
  }
  if (error instanceof DOMException) {
    if (error.name === 'NotAllowedError') return '无法录音，请在浏览器的站点权限中允许使用麦克风。';
    if (error.name === 'NotFoundError') return '未找到麦克风，请连接后再试。';
    if (error.name === 'NotSupportedError')
      return '当前浏览器无法录音，请使用支持麦克风的浏览器，打开本机 Curio。';
    if (error.name === 'NotReadableError') return '无法使用麦克风，请检查设备是否被占用。';
  }
  return '无法启动录音，请轻点麦克风重试。';
}

function join(left: string, right: string) {
  return left + (/[a-z0-9.!?]$/i.test(left) && /^[a-z0-9]/i.test(right) ? ' ' : '') + right;
}

export function useVoiceInput(input: Input) {
  const workspace = useAuthStore();
  const local = inject(voiceDeviceKey, undefined);
  const auth = useAuthStore(local);
  const settings = useSettingsStore(local);
  const masked = computed(() => workspace.masked || auth.masked);
  const inSettings = inject(settingsVisibleKey, null);
  const key = Symbol();
  const phase = ref<Phase>('idle');
  const active = computed(() => phase.value !== 'idle');
  const enabled = computed(
    () => workspace.view?.state === 'authenticated' &&
      workspace.view.user.role !== 'demo' && settings.voiceEnabled,
  );
  const blocked = computed(() => input.locked() || inSettings?.value || !enabled.value);
  const disabled = computed(
    () =>
      blocked.value ||
      (!active.value && (masked.value || input.composing.value || voiceActive.value)),
  );
  const transcript = ref('');
  const levels = ref(emptyLevels());
  const seconds = ref(0);
  const holding = ref(false);
  type Release = 'draft' | 'cancel' | 'send';
  const release = ref<Release>('draft');
  let session: AbortController | undefined;
  let finish: ((send: boolean) => Promise<void>) | undefined;
  let hold:
    { id: number; x: number; y: number; timer: number; field?: HTMLTextAreaElement } | undefined;
  let suppressClick = false;

  function clearHold() {
    clearTimeout(hold?.timer);
    hold = undefined;
    holding.value = false;
    release.value = 'draft';
  }

  function reset() {
    clearHold();
    if (owner.value === key) owner.value = undefined;
    session?.abort();
    session = undefined;
    finish = undefined;
    phase.value = 'idle';
    seconds.value = 0;
    levels.value = emptyLevels();
    transcript.value = '';
  }

  function stop(send = false) {
    if (phase.value === 'starting') reset();
    else if (phase.value === 'recording') {
      const current = session;
      void finish?.(send).catch((error) => {
        if (current !== session) return;
        reset();
        pushToast(explain(error), { variant: 'warning' });
      });
    }
  }

  function start() {
    if (disabled.value || active.value) return;
    const field = input.field();
    if (!field) return;
    const original = input.draft.value;
    const cursor = field.selectionStart;
    const controller = new AbortController();
    const { signal } = controller;
    const device = auth.client.signal;
    session = controller;
    owner.value = key;
    phase.value = 'starting';
    input.activate();
    const fail = (message: string) => {
      if (signal.aborted) return;
      reset();
      pushToast(message, { variant: 'warning' });
    };
    const cancelOnHide = () => {
      if (document.hidden) reset();
    };
    document.addEventListener('visibilitychange', cancelOnHide, { signal });
    window.addEventListener('pagehide', reset, { signal });
    window.addEventListener(
      'keydown',
      (event) => {
        if (event.key === 'Escape' && !event.isComposing) {
          event.preventDefault();
          event.stopPropagation();
          reset();
        }
      },
      { capture: true, signal },
    );
    // Keep captured audio in this session during a silent account recheck.
    function whenReady(editing = false) {
      return new Promise<void>((resolve) => {
        const listener = watch(
          () => !masked.value && (!editing || !input.composing.value),
          (ready) => {
            if (ready) done();
          },
        );
        function done() {
          listener();
          signal.removeEventListener('abort', done);
          resolve();
        }
        signal.addEventListener('abort', done, { once: true });
      });
    }
    let result = '';
    let failure = '';
    let deadline: number | undefined;
    signal.addEventListener('abort', () => clearTimeout(deadline), { once: true });
    function progress() {
      if (signal.aborted || phase.value !== 'finishing') return;
      clearTimeout(deadline);
      deadline = window.setTimeout(() => {
        failure = '语音识别超时，请检查连接后重新录音。';
        if (!result || masked.value || device.aborted || input.composing.value || blocked.value)
          return fail(failure);
        insert(false);
      }, 45_000);
    }
    // Local transcription is stateless. Retry only the unfinished segment,
    // never a conversation send, and never under a replacement device session.
    async function transcribe(audio: ArrayBuffer) {
      for (let attempt = 0; ; attempt++) {
        if (masked.value) await whenReady();
        signal.throwIfAborted();
        device.throwIfAborted();
        try {
          return await auth.client.transcribe(audio, signal);
        } catch (error) {
          const temporary =
            error instanceof ApiError
              ? error.code === 'NETWORK_ERROR' ||
                error.code === 'ACCESS_EXPIRED' ||
                [502, 503, 504].includes(error.status)
              : error instanceof DOMException && error.name === 'AbortError' && masked.value;
          if (attempt || !temporary || signal.aborted || device.aborted) throw error;
          if (!masked.value) await new Promise((resolve) => setTimeout(resolve, 400));
        }
      }
    }
    function insert(send: boolean) {
      const current = input.draft.value;
      const at = current === original ? cursor : current.length;
      const before = join(current.slice(0, at), result);
      const updated = before + current.slice(at);
      input.draft.value = updated;
      const submit = send && !failure && !device.aborted &&
        !signal.aborted && input.draft.value === updated;
      reset();
      if (submit) input.send();
      if (failure) pushToast('仅保留已识别的部分。' + failure, { variant: 'warning' });
      void nextTick(() => {
        if (field && input.field() === field) field.setSelectionRange(before.length, before.length);
      });
    }

    const pipeline = new SpeechPipeline({
      signal,
      transcribe,
      preview(text) {
        result = join(result, text.trim());
        transcript.value = result;
        progress();
      },
      fail(error) {
        failure = explain(error, true);
        stop();
      },
    });
    const segments = new SpeechSegments((pcm) => pipeline.enqueue(pcm));
    const frame = (samples: Int16Array) => {
      const level = segments.add(samples);
      levels.value = [...levels.value.slice(1), Math.min(1, Math.sqrt(level * 5))];
    };

    // A pending permission prompt must not delay feedback about a missing model.
    void auth.client
      .speechModel()
      .then((model) => {
        if (signal.aborted) return;
        if (model.state !== 'ready') {
          fail(missing);
          settings.speechModel = model;
          return;
        }
        pipeline.parallel = model.transport === 'pcm-segments' || model.transport === 'segments-v2';
      })
      .catch(() => {});

    void capture(signal, frame, () => fail('录音已中断，请检查麦克风后重试。'), holding.value)
      .then((end) => {
        if (signal.aborted) return;
        phase.value = 'recording';
        const began = performance.now();
        const timer = window.setInterval(() => {
          seconds.value = Math.floor((performance.now() - began) / 1000);
          if (seconds.value >= 120) stop();
        }, 250);
        signal.addEventListener('abort', () => clearInterval(timer), { once: true });
        finish = async (send) => {
          const releasedDraft = input.draft.value;
          const stopped = performance.now();
          phase.value = 'finishing';
          clearInterval(timer);
          await end();
          measureSpeech('captureEnd', stopped);
          if (signal.aborted) return;
          progress();
          segments.flush();
          await pipeline.drain();
          measureSpeech('finish', stopped);
          if (signal.aborted) return;
          if (!result) {
            if (failure) return fail(failure);
            reset();
            pushToast('未识别到语音', { variant: 'neutral' });
            return;
          }
          if (input.composing.value || masked.value) await whenReady(true);
          if (signal.aborted || blocked.value) return;
          insert(send && input.draft.value === releasedDraft);
        };
      })
      .catch((error) => fail(explain(error)));
  }

  function down(event: PointerEvent, writing = false) {
    if (!writing) suppressClick = false;
    if (event.button !== 0 || event.isPrimary === false || hold || disabled.value || active.value)
      return;
    const field = writing ? input.field() : undefined;
    if (writing) {
      if (!field || input.draft.value || document.activeElement === field) return;
      // 混合输入设备上的鼠标和笔仍可直接进入文字编辑。
      if (event.pointerType !== 'touch') return field.focus();
    }
    const element = event.currentTarget as Element;
    element.setPointerCapture?.(event.pointerId);
    hold = {
      field,
      id: event.pointerId,
      x: event.clientX,
      y: event.clientY,
      timer: window.setTimeout(() => {
        if (!hold) return;
        holding.value = true;
        suppressClick = true;
        start();
      }, 350),
    };
  }

  function actionAt(event: PointerEvent): Release {
    if (!hold) return 'draft';
    const dy = hold.y - event.clientY;
    if (dy >= 60) return 'cancel';
    const dx = event.clientX - hold.x;
    // The microphone can sit close to the right edge on narrow screens.
    const threshold = Math.max(24, Math.min(60, (window.innerWidth - hold.x) * 0.7));
    return dx >= threshold && dx > Math.abs(dy) ? 'send' : 'draft';
  }

  function move(event: PointerEvent) {
    if (!hold || hold.id !== event.pointerId) return;
    if (holding.value) {
      if (phase.value !== 'recording') return;
      const next = actionAt(event);
      if (next === release.value) return;
      release.value = next;
      if (next !== 'draft' && event.pointerType === 'touch') navigator.vibrate?.(12);
    } else if (Math.hypot(event.clientX - hold.x, event.clientY - hold.y) > 12) {
      suppressClick = true;
      clearHold();
    }
  }

  function up(event: PointerEvent) {
    if (!hold || hold.id !== event.pointerId) return;
    const tap = !holding.value && event.type === 'pointerup' ? hold.field : undefined;
    if (holding.value) {
      event.preventDefault();
      const action = actionAt(event);
      if (action === 'cancel' || event.type !== 'pointerup') reset();
      else stop(action === 'send' && release.value === 'send');
    }
    clearHold();
    // 在本次手势内同步聚焦，避免 iOS 因延迟到下一帧而不弹出键盘。
    tap?.focus();
  }

  function detachField() {
    // 远端草稿或键盘聚焦可能在松手前移除触摸层。
    if (hold?.field) reset();
  }

  function click(event: MouseEvent) {
    if (event.detail && suppressClick) return;
    if (active.value) stop();
    else start();
  }

  watch(
    [
      input.target,
      blocked,
      () => workspace.view?.state === 'authenticated' && workspace.view.session.id,
      () => auth.view?.state === 'authenticated' && auth.view.session.id,
    ],
    reset,
    { flush: 'sync' },
  );
  watch(machineActive(),active=>{if(!active){clearHold();stop()}},{flush:'sync'})
  onBeforeUnmount(reset);
  return {
    enabled,
    active,
    phase,
    disabled,
    seconds,
    transcript,
    levels,
    holding,
    release,
    down,
    detachField,
    move,
    up,
    click,
    cancel: reset,
  };
}
