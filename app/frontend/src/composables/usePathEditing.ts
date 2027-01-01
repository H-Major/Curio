import { computed, nextTick, watch } from 'vue';
import {
  pointCount,
  offsets,
  rebase,
  replaceSpans,
  sameSpans,
  type PathSpan,
  type PathItem,
} from '@/lib/pathSpans';

interface Edit {
  text: string;
  spans: PathSpan[];
  start: number;
  end: number;
}

// Keep a real textarea for IME, copy and mobile dictation. The mirror only paints backgrounds.
export function usePathEditing(
  field: () => HTMLTextAreaElement | null | undefined,
  scope: () => string | undefined,
  text: () => string,
  spans: () => PathSpan[],
  update: (text: string, spans: PathSpan[]) => void,
) {
  const ranges = computed(() => offsets(text(), spans()));
  const undo: Edit[] = [],
    redo: Edit[] = [];
  let pending: Edit | undefined;
  let nativeDeletion: Edit | undefined;
  let own: Pick<Edit, 'text' | 'spans'> | undefined;
  let active = false;
  function reset() {
    undo.length = redo.length = 0;
    active = false;
    own = pending = nativeDeletion = undefined;
  }
  watch(scope, reset, { flush: 'sync' });
  watch([text, spans], () => {
    if (own?.text !== text() || !sameSpans(own.spans, spans())) reset();
  });

  function selection() {
    const el = field()!;
    let start = el.selectionStart,
      end = el.selectionEnd;
    for (const r of ranges.value) {
      if (start === end && start > r.start && start < r.end) {
        start = end = start - r.start < r.end - start ? r.start : r.end;
      } else {
        if (start > r.start && start < r.end) start = r.start;
        if (end > r.start && end < r.end) end = r.end;
      }
    }
    if (el.selectionStart !== start || el.selectionEnd !== end) el.setSelectionRange(start, end);
    return { text: text(), spans: spans(), start, end };
  }
  function commit(value: string, marks: PathSpan[], caret?: number, end = caret) {
    own = { text: value, spans: marks };
    update(value, marks);
    if (caret === undefined) return;
    const el = field()!;
    el.value = value;
    el.setSelectionRange(caret, end!);
    void nextTick(() => {
      if (field() === el && el.value === value) el.setSelectionRange(caret, end!);
    });
  }
  function remember(before: Edit) {
    if (undo.length >= 100) undo.shift();
    undo.push(before);
    redo.length = 0;
  }
  function replace(before: Edit, value: string, kind?: PathItem['kind']) {
    const { text, spans, start, end } = before;
    active = true;
    remember(before);
    const prefix = text.slice(0, start);
    const marks = replaceSpans(
      spans,
      pointCount(prefix),
      pointCount(text.slice(0, end)),
      pointCount(value),
      kind,
    );
    commit(prefix + value + text.slice(end), marks, start + value.length);
  }
  function insert(item: PathItem, before: Edit) {
    if (
      before.text !== text() ||
      !sameSpans(before.spans, spans()) ||
      !field() ||
      field()?.readOnly ||
      field()?.disabled
    )
      return;
    field()?.focus({ preventScroll: true });
    replace(before, item.path, item.kind);
  }
  function history(e: Event, forward: boolean) {
    if (!active || !e.cancelable) return;
    e.preventDefault();
    const previous = (forward ? redo : undo).pop();
    if (!previous) return;
    (forward ? undo : redo).push(selection());
    commit(previous.text, previous.spans, previous.start, previous.end);
  }
  function remove(e: Event, backward: boolean) {
    const before = selection();
    const target = ranges.value.find((r) =>
      before.start === before.end
        ? backward
          ? before.start === r.end
          : before.start === r.start
        : r.end > before.start && r.start < before.end,
    );
    if (!target) return;
    const range = {
      ...before,
      start: Math.min(before.start, target.start),
      end: Math.max(before.end, target.end),
    };
    // Some soft keyboards report a non-cancellable beforeinput.
    if (!e.cancelable) {
      nativeDeletion = range;
      return;
    }
    e.preventDefault();
    replace(range, '');
  }
  function keydown(e: KeyboardEvent) {
    if (field()?.readOnly || e.isComposing || e.keyCode === 229 || e.altKey) return;
    if (e.ctrlKey || e.metaKey) {
      if (e.key.toLowerCase() === 'z') history(e, e.shiftKey);
      else if (e.key.toLowerCase() === 'y') history(e, true);
      return;
    }
    if (!ranges.value.length) return;
    if (e.key === 'Backspace' || e.key === 'Delete') return remove(e, e.key === 'Backspace');
    if (!['ArrowLeft', 'ArrowRight'].includes(e.key) || e.shiftKey) return;
    const { start, end } = selection();
    if (start !== end) return;
    const left = e.key === 'ArrowLeft';
    const target = ranges.value.find((r) => (left ? r.end : r.start) === start);
    if (!target) return;
    e.preventDefault();
    const pos = left ? target.start : target.end;
    field()?.setSelectionRange(pos, pos);
  }
  function beforeInput(e: Event) {
    pending = nativeDeletion = undefined;
    const event = e as InputEvent;
    if (event.defaultPrevented || field()?.readOnly) return;
    const type = event.inputType;
    if (type === 'historyUndo' || type === 'historyRedo') return history(e, type === 'historyRedo');
    if (event.isComposing) return;
    if (type === 'deleteContentBackward' || type === 'deleteContentForward')
      remove(e, type.endsWith('Backward'));
    if (!e.defaultPrevented) pending = selection();
  }
  function input(value: string) {
    const before = pending;
    pending = undefined;
    if (nativeDeletion) {
      const range = nativeDeletion;
      nativeDeletion = undefined;
      replace(range, '');
      return;
    }
    if (!spans().length && !active) {
      commit(value, []);
      return;
    }
    if (before) remember(before);
    active = true;
    // Use the real range for replacements, even if pasted text equals the selection.
    if (
      before &&
      before.end > before.start &&
      value.startsWith(before.text.slice(0, before.start)) &&
      value.endsWith(before.text.slice(before.end))
    ) {
      const to = pointCount(before.text.slice(0, before.end));
      const added = value.slice(before.start, value.length - (before.text.length - before.end));
      commit(
        value,
        replaceSpans(before.spans, pointCount(before.text.slice(0, before.start)), to, pointCount(added)),
      );
      return;
    }
    const limit = before
      ? pointCount(text().slice(0, Math.min(before.start, field()?.selectionStart ?? before.start)))
      : undefined;
    commit(value, rebase(text(), value, spans(), limit));
  }
  return { selection, insert, beforeInput, keydown, input };
}
