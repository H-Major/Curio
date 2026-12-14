export interface ViewportRect {
  top: number;
  left: number;
  width: number;
  height: number;
}

export type FloatingPlacement = 'bottom' | 'top' | 'right' | 'left' | 'center';

export interface FloatingCardPosition {
  left: number;
  top: number;
  placement: FloatingPlacement;
}

function clampCoord(value: number, min: number, max: number): number {
  if (max < min) return min;
  return Math.max(min, Math.min(max, value));
}

/**
 * 计算划词浮出控件在视口内的坐标：
 * 1. 优先放在选区正下方（不遮挡选文），水平以选区中心对齐；
 * 2. 下方空间不足则翻转至选区正上方；
 * 3. 上下均不足时尝试选区右侧或左侧；
 * 4. 全部不足时按上下剩余空间更大的一侧贴边 clamp，确保始终完整落于视口安全区内；
 * 5. 无锚点矩形时居中偏上兜底。
 */
export function computeFloatingCardPosition(
  anchorRect: ViewportRect | null,
  cardSize: { width: number; height: number },
  viewport: { width: number; height: number },
  options: { gap?: number; margin?: number } = {},
): FloatingCardPosition {
  const gap = options.gap ?? 10;
  const margin = options.margin ?? 12;
  const cw = Math.max(0, cardSize.width);
  const ch = Math.max(0, cardSize.height);
  const vw = Math.max(margin * 2, viewport.width);
  const vh = Math.max(margin * 2, viewport.height);
  const maxLeft = Math.max(margin, vw - cw - margin);
  const maxTop = Math.max(margin, vh - ch - margin);

  if (!anchorRect) {
    return {
      left: Math.round(clampCoord((vw - cw) / 2, margin, maxLeft)),
      top: Math.round(clampCoord((vh - ch) * 0.32, margin, maxTop)),
      placement: 'center',
    };
  }

  const centerX = anchorRect.left + anchorRect.width / 2;
  const alignedLeft = clampCoord(centerX - cw / 2, margin, maxLeft);

  const spaceBelow = vh - (anchorRect.top + anchorRect.height) - gap - margin;
  const spaceAbove = anchorRect.top - gap - margin;
  const spaceRight = vw - (anchorRect.left + anchorRect.width) - gap - margin;
  const spaceLeft = anchorRect.left - gap - margin;

  if (spaceBelow >= ch) {
    return {
      left: Math.round(alignedLeft),
      top: Math.round(clampCoord(anchorRect.top + anchorRect.height + gap, margin, maxTop)),
      placement: 'bottom',
    };
  }

  if (spaceAbove >= ch) {
    return {
      left: Math.round(alignedLeft),
      top: Math.round(clampCoord(anchorRect.top - ch - gap, margin, maxTop)),
      placement: 'top',
    };
  }

  const centerY = anchorRect.top + anchorRect.height / 2;
  const alignedTop = clampCoord(centerY - ch / 2, margin, maxTop);

  if (spaceRight >= cw) {
    return {
      left: Math.round(clampCoord(anchorRect.left + anchorRect.width + gap, margin, maxLeft)),
      top: Math.round(alignedTop),
      placement: 'right',
    };
  }

  if (spaceLeft >= cw) {
    return {
      left: Math.round(clampCoord(anchorRect.left - cw - gap, margin, maxLeft)),
      top: Math.round(alignedTop),
      placement: 'left',
    };
  }

  const preferBottom = spaceBelow >= spaceAbove;
  const fallbackTop = preferBottom
    ? clampCoord(anchorRect.top + anchorRect.height + gap, margin, maxTop)
    : clampCoord(anchorRect.top - ch - gap, margin, maxTop);

  return {
    left: Math.round(alignedLeft),
    top: Math.round(fallbackTop),
    placement: preferBottom ? 'bottom' : 'top',
  };
}
