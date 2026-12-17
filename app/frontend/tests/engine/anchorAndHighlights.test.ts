import { describe, expect, it } from 'vitest';
import {
  NORMALIZATION_VERSION,
  applyHighlightsToDom,
  codePointLength,
  locateAnchor,
  splitHighlightSegments,
  utf16OffsetToCodePointOffset,
} from '@/engine';
import type { SelectionAnchorRecord as AnchorRecord } from '@/types/api';

function makeAnchor(partial: Partial<AnchorRecord> & { id: string; exact_text: string }): AnchorRecord {
  return {
    message_version_id: 'v1',
    start_offset: 0,
    end_offset: codePointLength(partial.exact_text),
    prefix: '',
    suffix: '',
    normalization_version: NORMALIZATION_VERSION,
    child_branch_id: `branch-${partial.id}`,
    child_branch_title: `子分支 ${partial.id}`,
    created_at: '2026-12-14T00:00:00.000Z',
    ...partial,
  };
}

describe('anchorLocator & highlightSegments & domHighlighter', () => {
  it('locates exact offset first and recovers via unique context when offset drifts', () => {
    const text = '理解🌱递归需要例子，理解递归还需要可视化分析。';
    const target = '递归';
    const secondUtf16 = text.lastIndexOf(target);
    const secondCp = utf16OffsetToCodePointOffset(text, secondUtf16);

    // 1. Exact offset match
    const exactLoc = locateAnchor(text, {
      start_offset: secondCp,
      end_offset: secondCp + 2,
      exact_text: target,
      prefix: '理解',
      suffix: '还需要',
    });
    expect(exactLoc).toEqual({
      found: true,
      strategy: 'offset',
      start: secondCp,
      end: secondCp + 2,
    });

    // 2. Drifted offset -> recovered uniquely via prefix/suffix
    const driftedLoc = locateAnchor(text, {
      start_offset: 0,
      end_offset: 2,
      exact_text: target,
      prefix: '理解',
      suffix: '还需要可视化',
    });
    expect(driftedLoc).toEqual({
      found: true,
      strategy: 'context',
      start: secondCp,
      end: secondCp + 2,
    });
  });

  it('refuses to guess when repeated text has ambiguous context or text is missing', () => {
    const repeated = '核心概念与核心概念具有相同的核心概念表述';
    const amb = locateAnchor(repeated, {
      start_offset: 100,
      end_offset: 104,
      exact_text: '核心概念',
      prefix: '',
      suffix: '',
    });
    expect(amb.found).toBe(false);
    if (!amb.found) expect(amb.reason).toBe('ambiguous');

    const missing = locateAnchor(repeated, {
      start_offset: 0,
      end_offset: 4,
      exact_text: '不存在的术语',
      prefix: '前文',
      suffix: '后文',
    });
    expect(missing.found).toBe(false);
    if (!missing.found) expect(missing.reason).toBe('not_found');
  });

  it('splits overlapping, nested, and identical intervals into non-overlapping segments with badges', () => {
    const a1 = makeAnchor({ id: 'a1', exact_text: '尾调用优化' });
    const a2 = makeAnchor({ id: 'a2', exact_text: '调用优化与栈帧' });
    const a3 = makeAnchor({ id: 'a3', exact_text: '调用优化' });

    const segments = splitHighlightSegments([
      { anchor: a1, start: 0, end: 5 },
      { anchor: a2, start: 1, end: 8 },
      { anchor: a3, start: 1, end: 5 },
    ]);

    expect(segments.map((s) => [s.start, s.end, s.anchors.length, s.isOverlap, s.showOverlapBadge])).toEqual([
      [0, 1, 1, false, false],
      [1, 5, 3, true, true],
      [5, 8, 1, false, false],
    ]);
  });

  it('applies highlights onto DOM safely with Emoji, overlap badge, flash target, and degraded anchors', () => {
    const root = document.createElement('div');
    root.innerHTML = '<p>深入理解🌱尾调用优化与栈帧复用机制</p>';
    document.body.appendChild(root);

    const norm = '深入理解🌱尾调用优化与栈帧复用机制';
    const start1 = utf16OffsetToCodePointOffset(norm, norm.indexOf('尾调用优化'));
    const start2 = utf16OffsetToCodePointOffset(norm, norm.indexOf('尾调用优化与栈帧复用'));

    const a1 = makeAnchor({
      id: 'a1',
      start_offset: start1,
      end_offset: start1 + 5,
      exact_text: '尾调用优化',
      prefix: '深入理解🌱',
      suffix: '与栈帧',
    });
    const a2 = makeAnchor({
      id: 'a2',
      start_offset: start2,
      end_offset: start2 + 10,
      exact_text: '尾调用优化与栈帧复用',
      prefix: '深入理解🌱',
      suffix: '机制',
    });
    const aBroken = makeAnchor({
      id: 'a-broken',
      start_offset: 200,
      end_offset: 205,
      exact_text: '完全缺失的原文',
      prefix: '无',
      suffix: '无',
    });

    const report = applyHighlightsToDom(root, [a1, a2, aBroken], { flashAnchorId: 'a1' });

    expect(report.locatedAnchorIds).toEqual(['a1', 'a2']);
    expect(report.failedAnchors.map((a) => a.id)).toEqual(['a-broken']);
    expect(report.flashElement).not.toBeNull();
    expect(report.flashElement?.classList.contains('curio-anchor-flash')).toBe(true);

    const marks = root.querySelectorAll('mark.curio-anchor-mark');
    expect(marks.length).toBe(2);
    expect(marks[0].textContent).toBe('尾调用优化');
    expect(marks[0].classList.contains('curio-anchor-mark--overlap')).toBe(true);
    expect(marks[1].textContent).toBe('与栈帧复用');
    expect(marks[1].classList.contains('curio-anchor-mark--overlap')).toBe(false);

    const badges = root.querySelectorAll('.curio-anchor-badge');
    expect(badges.length).toBe(1);
    expect(badges[0].textContent).toBe('2');

    // Re-applying must be idempotent and preserve exact text content without corrupting Emoji
    const report2 = applyHighlightsToDom(root, [a1]);
    expect(report2.locatedAnchorIds).toEqual(['a1']);
    expect(root.querySelectorAll('.curio-anchor-badge').length).toBe(0);
    expect(root.textContent).toBe(norm);

    root.remove();
  });
});
