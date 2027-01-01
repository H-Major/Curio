<script setup lang="ts">
import { useLayer } from '@/remote/controller';
const machineLayer = useLayer();
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { Check, GitBranchPlus, MessageSquarePlus, MessageSquareText, X } from 'lucide-vue-next';
import { isPointInSelection } from '@/engine/selection';
import type { SelectionDraft } from '@/stores/branch';

const props = defineProps<{
  selection: SelectionDraft;
  allowQuote?: boolean;
  allowSide?: boolean;
  locked?: boolean;
}>();

const emit = defineEmits<{
  'create-child': [];
  'start-quote': [];
  'add-to-side': [];
  'add-to-chat': [note: string, focusComposer: boolean];
  dismiss: [];
}>();

const popoverRef = ref<HTMLElement | null>(null);
const editing = computed(() => props.selection.editingQuote);
const input = ref<HTMLInputElement>();

async function startQuote() {
  emit('start-quote');
  await nextTick();
  input.value?.focus({ preventScroll: true });
}

function finishQuote(focusComposer = true) {
  // Outside presses can precede the IME's final input event.
  if (!props.locked) emit('add-to-chat', input.value?.value.trim() ?? '', focusComposer);
}

function closePopover() {
  if (editing.value) finishQuote(false);
  else emit('dismiss');
}

function onInputKey(event: KeyboardEvent) {
  if (event.isComposing || event.keyCode === 229) return;
  if (event.key === 'Enter') {
    event.preventDefault();
    if (!event.repeat) finishQuote();
  } else if (event.key === 'Escape') {
    finishQuote();
  }
}

let checkedRange: Range | undefined;

watch(
  () => props.selection,
  () => {
    const selection = window.getSelection();
    checkedRange = selection?.rangeCount === 1 ? selection.getRangeAt(0).cloneRange() : undefined;
  },
  { immediate: true },
);

// 选区正上方弹出；靠近视口顶部 (< 96px) 时自动翻转至下方
const positionStyle = computed(() => {
  const { top, left, width, height } = props.selection.rect;
  const centerX = left + width / 2;
  const count =
    Number(!props.selection.sideOnly) + Number(!!props.allowSide) + Number(!!props.allowQuote);
  const inset = Math.min(window.innerWidth / 2, editing.value ? 156 : count * 66);
  const clampedX = Math.max(inset, Math.min(window.innerWidth - inset, centerX));
  const flipBelow = top < 96;
  return {
    left: `${clampedX}px`,
    top: `${flipBelow ? Math.min(top + height + 8, window.innerHeight - 96) : top - 8}px`,
    translate: flipBelow ? '-50%' : '-50% -100%',
  };
});

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && !event.isComposing) {
    closePopover();
  }
}

function onPointerDown(event: MouseEvent) {
  if (!editing.value && event.button === 2 && isPointInSelection(event)) return;
  const target = event.target as Node | null;
  if (target && popoverRef.value?.contains(target)) {
    return;
  }
  closePopover();
}

function onSelectionChange() {
  if (editing.value || props.selection.sideOnly) return;
  const selection = window.getSelection();
  const range = selection?.rangeCount === 1 ? selection.getRangeAt(0) : undefined;
  if (
    !range ||
    range.collapsed ||
    !checkedRange ||
    range.startContainer !== checkedRange.startContainer ||
    range.endContainer !== checkedRange.endContainer ||
    range.startOffset !== checkedRange.startOffset ||
    range.endOffset !== checkedRange.endOffset
  ) {
    emit('dismiss');
  }
}

onMounted(() => {
  window.addEventListener('keydown', onKeydown);
  window.addEventListener('resize', closePopover);
  document.addEventListener('mousedown', onPointerDown, true);
  document.addEventListener('selectionchange', onSelectionChange);
});

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown);
  window.removeEventListener('resize', closePopover);
  document.removeEventListener('mousedown', onPointerDown, true);
  document.removeEventListener('selectionchange', onSelectionChange);
});
</script>

<template>
  <Teleport :to="machineLayer">
    <Transition name="curio-popover" appear>
      <div
        ref="popoverRef"
        :role="editing ? 'group' : 'toolbar'"
        :aria-label="editing ? '添加到对话' : '划词操作'"
        data-testid="selection-popover"
        class="fixed z-50"
        :style="positionStyle"
      >
        <div v-if="editing" class="quote-editor">
          <div class="min-w-0 flex-1">
            <div class="truncate text-[11px] leading-[14px] text-[var(--text-muted)]">
              {{ selection.anchor.exact_text }}
            </div>
            <input
              ref="input"
              class="block w-full bg-transparent text-[13px] leading-[18px] outline-none"
              aria-label="补充说明"
              placeholder="添加可选评论…"
              @keydown.stop="onInputKey"
            />
          </div>
          <button type="button" class="cancel" aria-label="取消" @click="emit('dismiss')">
            <X :size="16" :stroke-width="1.75" />
          </button>
          <button
            type="button"
            class="confirm"
            aria-label="完成"
            :disabled="locked"
            @click="finishQuote()"
          >
            <Check :size="15" />
          </button>
        </div>
        <div v-else class="selection-actions" @mousedown.prevent>
          <button
            v-if="!selection.sideOnly"
            type="button"
            class="curio-selection-action"
            @click="emit('create-child')"
          >
            <GitBranchPlus :size="15" :stroke-width="1.75" aria-hidden="true" />
            新建分支
          </button>
          <button
            v-if="allowQuote"
            type="button"
            class="curio-selection-action"
            :disabled="locked"
            @click="startQuote"
          >
            <MessageSquarePlus :size="15" :stroke-width="1.75" aria-hidden="true" />
            添加到对话
          </button>
          <button
            v-if="allowSide"
            type="button"
            class="curio-selection-action"
            @click="emit('add-to-side')"
          >
            <MessageSquareText :size="15" :stroke-width="1.75" aria-hidden="true" />
            添加到侧聊
          </button>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.selection-actions,
.quote-editor {
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  color: var(--text-primary);
  box-shadow: var(--shadow-popover);
}
.selection-actions {
  max-width: 96vw;
  overflow-x: auto;
  display: flex;
  align-items: center;
}
.selection-actions button {
  flex-shrink: 0;
  border: 0;
  box-shadow: none;
}
.selection-actions button + button {
  position: relative;
}
.selection-actions button + button::before {
  content: '';
  position: absolute;
  left: 0;
  height: 16px;
  border-left: 1px solid var(--border-default);
}
.quote-editor {
  display: flex;
  align-items: center;
  gap: 7px;
  width: min(296px, 96vw);
  height: 46px;
  padding: 0 8px 0 17px;
  border-radius: 999px;
}
.quote-editor button {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  cursor: pointer;
}
.cancel {
  background: transparent;
  border: 0;
  color: var(--text-secondary);
}
.cancel:hover {
  color: var(--text-primary);
}
.confirm {
  border-radius: 50%;
  background: var(--text-primary);
  color: var(--bg-surface);
}
.confirm:hover {
  opacity: 0.85;
}
button:disabled {
  cursor: default;
  opacity: 0.5;
}
</style>
