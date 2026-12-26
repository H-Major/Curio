import { onBeforeUnmount, onMounted, ref, watch, type Ref } from 'vue';

// 拖动过程中浏览器可能只公开类型，松手时才能读取 File 对象。
function hasFiles(event: DragEvent) {
  const data = event.dataTransfer;
  return (
    !!data &&
    (data.files?.length > 0 ||
      Array.from(data.types ?? []).includes('Files') ||
      Array.from(data.items ?? []).some((item) => item.kind === 'file'))
  );
}

// 禁用、只读、侧栏等位置也不能让浏览器用文件替换当前页面。
// 这里不分发文件，上传只由命中面板的捕获监听器处理。
export function useFileNavigationGuard() {
  function preventOpen(event: DragEvent) {
    if (!hasFiles(event)) return;
    event.preventDefault();
    if (event.type === 'dragover' && event.dataTransfer) event.dataTransfer.dropEffect = 'none';
  }

  const events = ['dragenter', 'dragover', 'drop'] as const;
  onMounted(() => {
    for (const name of events) window.addEventListener(name, preventOpen, true);
  });
  onBeforeUnmount(() => {
    for (const name of events) window.removeEventListener(name, preventOpen, true);
  });
}

export function useAttachmentDrop(
  zone: Ref<HTMLElement | undefined>,
  disabled: () => boolean,
  receive: (files: File[]) => void,
) {
  const hovering = ref(false);
  let pane: HTMLElement | undefined;
  let lastTarget: EventTarget | null = null;
  let expiry: ReturnType<typeof setTimeout> | undefined;
  const listeners = new AbortController();

  function clear() {
    clearTimeout(expiry);
    lastTarget = null;
    hovering.value = false;
  }

  function allowed(event: DragEvent) {
    return !disabled() && event.target instanceof Element && !event.target.closest('[inert]');
  }

  function hover(event: DragEvent) {
    if (!hasFiles(event)) return;
    event.preventDefault();
    if (!allowed(event)) return clear();
    if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy';
    lastTarget = event.target;
    hovering.value = true;
    // 系统取消外部拖动可能不派发任何结束事件。正常拖动会持续收到 dragover。
    clearTimeout(expiry);
    expiry = setTimeout(clear, 1500);
  }

  function leave(event: DragEvent) {
    // 浏览器先进入新元素再离开旧元素，忽略迟到的子元素离开事件。
    if (event.target !== lastTarget) return;
    if (event.relatedTarget instanceof Node && pane?.contains(event.relatedTarget)) return;
    clear();
  }

  function drop(event: DragEvent) {
    clear();
    if (!hasFiles(event)) return;
    event.preventDefault();
    event.stopPropagation();
    if (!allowed(event)) return;
    const files = Array.from(event.dataTransfer?.files ?? []);
    if (files.length) receive(files);
  }

  watch(disabled, clear);
  onMounted(() => {
    const el = zone.value!;
    pane = el.closest<HTMLElement>('[data-attachment-pane]') ?? el;
    const options = { capture: true, signal: listeners.signal };
    pane.addEventListener('dragenter', hover, options);
    pane.addEventListener('dragover', hover, options);
    pane.addEventListener('dragleave', leave, options);
    pane.addEventListener('drop', drop, options);
  });
  onBeforeUnmount(() => {
    clearTimeout(expiry);
    listeners.abort();
  });

  // 系统文件拖出窗口或在其他元素松手时，原目标不一定收到 dragleave。
  watch(hovering, (active, _, onCleanup) => {
    if (!active) return;
    const end = new AbortController();
    onCleanup(() => end.abort());
    const options = { capture: true, signal: end.signal };
    function outside(event: DragEvent) {
      if (!(event.target instanceof Node) || !pane?.contains(event.target)) clear();
    }
    window.addEventListener('dragenter', outside, options);
    window.addEventListener('dragover', outside, options);
    window.addEventListener('drop', clear, options);
    window.addEventListener('dragend', clear, options);
    window.addEventListener('blur', clear, { signal: end.signal });
    window.addEventListener(
      'keydown',
      (event) => {
        if (event.key === 'Escape') clear();
      },
      options,
    );
    window.addEventListener('pagehide', clear, options);
    document.addEventListener('visibilitychange', clear, options);
  });
  return hovering;
}
