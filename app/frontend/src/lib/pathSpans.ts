export interface PathSpan {
  start: number;
  end: number;
  kind: 'file' | 'directory';
}
export interface PathItem {
  path: string;
  kind: PathSpan['kind'];
}
export const pointCount = (text: string) => Array.from(text).length;
export const sameSpans = (a?: PathSpan[], b?: PathSpan[]) =>
  (a?.length ?? 0) === (b?.length ?? 0) &&
  (a ?? []).every(
    ({ start, end, kind }, i) => start === b?.[i].start && end === b[i].end && kind === b[i].kind,
  );

export function shift(spans: PathSpan[] = [], delta: number) {
  return spans.map(({ start, end, kind }) => ({ start: start + delta, end: end + delta, kind }));
}

// Only the textarea uses UTF-16 positions. Store, render and transmit code points.
export function offsets(text: string, spans: PathSpan[] = []) {
  if (!spans.length) return [];
  const units = [0];
  for (const char of text) units.push(units[units.length - 1] + char.length);
  let prior = 0;
  const result: PathSpan[] = [];
  for (const { start, end, kind } of spans) {
    if (!(
      Number.isInteger(start) &&
      Number.isInteger(end) &&
      start >= prior &&
      start < end &&
      end < units.length &&
      (kind === 'file' || kind === 'directory')
    ))
      return [];
    result.push({ start: units[start], end: units[end], kind });
    prior = end;
  }
  return result;
}

export function replaceSpans(
  spans: PathSpan[],
  from: number,
  to: number,
  added: number,
  kind?: PathSpan['kind'],
) {
  return [
    ...spans.filter((s) => s.end <= from),
    ...(kind ? [{ start: from, end: from + added, kind }] : []),
    ...shift(
      spans.filter((s) => s.start >= to),
      added - (to - from),
    ),
  ];
}

// External changes (voice input or a quote prefix) are one contiguous replacement.
// Dropped metadata never reappears just because the same path is typed again.
export function rebase(old: string, text: string, spans?: PathSpan[], limit = Infinity) {
  if (!spans?.length) return [];
  const a = Array.from(old),
    b = Array.from(text);
  let start = 0,
    suffix = 0;
  while (start < limit && start < a.length && a[start] === b[start]) start++;
  while (
    suffix < Math.min(a.length, b.length) - start &&
    a[a.length - 1 - suffix] === b[b.length - 1 - suffix]
  )
    suffix++;
  return replaceSpans(spans, start, a.length - suffix, b.length - start - suffix);
}

export function submission(text: string, spans?: PathSpan[]) {
  if (!spans?.length) return { question: text.trim() };
  const chars = Array.from(text);
  const start = Math.min(spans[0].start, chars.length - pointCount(text.trimStart()));
  const end = Math.max(spans[spans.length - 1].end, pointCount(text.trimEnd()));
  return { question: chars.slice(start, end).join(''), path_spans: shift(spans, -start) };
}
