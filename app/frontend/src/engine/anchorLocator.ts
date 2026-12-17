import type { SelectionAnchor } from '@/types/api';
import { codePointLength, sliceByCodePoints } from './textModel';

export type AnchorLocationResult =
  | {
      found: true;
      strategy: 'offset' | 'context';
      start: number;
      end: number;
    }
  | {
      found: false;
      reason: 'empty' | 'not_found' | 'ambiguous' | 'context_mismatch';
    };

/**
 * 在规范化文本中查找 target 的所有 Unicode 码点起始位置
 */
function findAllCodePointOccurrences(textCps: string[], targetCps: string[]): number[] {
  const matches: number[] = [];
  if (targetCps.length === 0 || targetCps.length > textCps.length) return matches;

  const limit = textCps.length - targetCps.length;
  for (let i = 0; i <= limit; i++) {
    let ok = true;
    for (let j = 0; j < targetCps.length; j++) {
      if (textCps[i + j] !== targetCps[j]) {
        ok = false;
        break;
      }
    }
    if (ok) matches.push(i);
  }
  return matches;
}

/**
 * 计算候选位置与 prefix / suffix 的尾部与头部匹配码点数
 */
function scoreCandidateContext(
  textCps: string[],
  start: number,
  end: number,
  prefixCps: string[],
  suffixCps: string[],
): { prefixMatched: number; suffixMatched: number; exactBoth: boolean } {
  let prefixMatched = 0;
  for (let i = 1; i <= prefixCps.length; i++) {
    const textIdx = start - i;
    const prefIdx = prefixCps.length - i;
    if (textIdx < 0 || textCps[textIdx] !== prefixCps[prefIdx]) break;
    prefixMatched += 1;
  }

  let suffixMatched = 0;
  for (let i = 0; i < suffixCps.length; i++) {
    const textIdx = end + i;
    if (textIdx >= textCps.length || textCps[textIdx] !== suffixCps[i]) break;
    suffixMatched += 1;
  }

  const prefixExact = prefixCps.length === 0 || prefixMatched === prefixCps.length;
  const suffixExact = suffixCps.length === 0 || suffixMatched === suffixCps.length;

  return {
    prefixMatched,
    suffixMatched,
    exactBoth: prefixExact && suffixExact,
  };
}

/**
 * 锚点校验与重新定位（PRD §5.2 & 技术选型 §2.2）：
 * 1. 优先按 [start_offset, end_offset) 精确校验 exact_text；
 * 2. 若偏移漂移，按 exact_text + prefix/suffix 前后文唯一匹配；
 * 3. 若不存在、上下文完全失配或存在多处歧义，绝不猜测位置，返回 found: false 触发降级提示。
 */
export function locateAnchor(
  normalizedText: string,
  anchor: Pick<SelectionAnchor, 'start_offset' | 'end_offset' | 'exact_text' | 'prefix' | 'suffix'>,
): AnchorLocationResult {
  const exactLen = codePointLength(anchor.exact_text);
  if (exactLen === 0) {
    return { found: false, reason: 'empty' };
  }

  const totalLen = codePointLength(normalizedText);

  // 1. 优先按存储码点偏移精确校验
  if (
    anchor.start_offset >= 0 &&
    anchor.end_offset > anchor.start_offset &&
    anchor.end_offset <= totalLen
  ) {
    const directSlice = sliceByCodePoints(normalizedText, anchor.start_offset, anchor.end_offset);
    if (directSlice === anchor.exact_text) {
      return {
        found: true,
        strategy: 'offset',
        start: anchor.start_offset,
        end: anchor.end_offset,
      };
    }
  }

  // 2. 偏移校验未命中时，按 exact_text 与前后文进行唯一重定位
  const textCps = Array.from(normalizedText);
  const targetCps = Array.from(anchor.exact_text);
  const prefixCps = Array.from(anchor.prefix ?? '');
  const suffixCps = Array.from(anchor.suffix ?? '');

  const occurrences = findAllCodePointOccurrences(textCps, targetCps);
  if (occurrences.length === 0) {
    return { found: false, reason: 'not_found' };
  }

  const scored = occurrences.map((start) => {
    const end = start + targetCps.length;
    const ctx = scoreCandidateContext(textCps, start, end, prefixCps, suffixCps);
    return {
      start,
      end,
      totalScore: ctx.prefixMatched + ctx.suffixMatched,
      ...ctx,
    };
  });

  // 单次出现：若前后文信息非空但完全不匹配则判失效；否则唯一确认
  if (scored.length === 1) {
    const only = scored[0];
    const hasContextHints = prefixCps.length > 0 || suffixCps.length > 0;
    if (hasContextHints && only.totalScore === 0) {
      return { found: false, reason: 'context_mismatch' };
    }
    return {
      found: true,
      strategy: 'context',
      start: only.start,
      end: only.end,
    };
  }

  // 多次出现（重复文本歧义场景）：必须有唯一上下文胜出，绝不猜测
  const exactMatches = scored.filter((s) => s.exactBoth && (prefixCps.length > 0 || suffixCps.length > 0));
  if (exactMatches.length === 1) {
    return {
      found: true,
      strategy: 'context',
      start: exactMatches[0].start,
      end: exactMatches[0].end,
    };
  }
  if (exactMatches.length > 1) {
    return { found: false, reason: 'ambiguous' };
  }

  // 退而求其次检查局部前后文最高分是否严格唯一且有实质匹配
  const maxScore = Math.max(...scored.map((s) => s.totalScore));
  if (maxScore <= 0) {
    return { found: false, reason: 'ambiguous' };
  }
  const best = scored.filter((s) => s.totalScore === maxScore);
  if (best.length !== 1) {
    return { found: false, reason: 'ambiguous' };
  }

  // 要求上下文匹配具有最低辨识度（至少匹配 2 个码点或覆盖完整单侧上下文）
  const winner = best[0];
  const minRequired = Math.min(2, Math.max(prefixCps.length, suffixCps.length));
  if (winner.totalScore < minRequired) {
    return { found: false, reason: 'ambiguous' };
  }

  return {
    found: true,
    strategy: 'context',
    start: winner.start,
    end: winner.end,
  };
}
