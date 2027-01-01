/** 面板坐标都用 CSS px。extent 含输入区留白，不含临时收缩补偿。 */
export interface ScrollLayout {
  height: number;
  extent: number;
  inset: number;
  top: number;
}

export function bottomOf({ extent, height }: ScrollLayout) {
  return Math.max(0, extent - height);
}

// 浏览器可以在同帧先按旧内容裁剪，再插入新问题。两次裁剪都不能当成手势。
export function movedByReader(previous: ScrollLayout, current: ScrollLayout) {
  const expected = Math.min(previous.top, bottomOf(current));
  if (Math.abs(current.top - expected) <= 1) return false;
  const intermediate = Math.max(0, previous.extent - current.height);
  return intermediate >= previous.top || Math.abs(current.top - intermediate) > 1;
}

/** 视口与输入区同帧变化时，只同步让出旧正文被遮住的部分。正文增量继续走动画。 */
export function rebaseViewport(previous: ScrollLayout, current: ScrollLayout) {
  const resized = Math.max(0, previous.extent + current.inset - previous.inset - current.height);
  const shift = Math.max(0, resized - bottomOf(previous));
  // 收键盘遇到新消息，先合并布局，不能从已被浏览器裁剪的中间位置重新追赶。
  return Math.min(bottomOf(current), previous.top + shift);
}

const MAX_SPEED = 2600;
const MAX_ACCELERATION = 9000;
const EASE_OUT = 0.07;

export interface ScrollMotion {
  velocity: number;
  remainder: number;
}

// 目标随排版更新，保留当前速度。按剩余刹车距离减速，掉帧后限制单次位移。
export function advanceScroll(motion: ScrollMotion, layout: ScrollLayout, elapsedMs: number) {
  const dt = Math.min(32, Math.max(0, elapsedMs)) / 1000;
  const position = layout.top + motion.remainder;
  const distance = Math.max(0, bottomOf(layout) - position);
  const change = MAX_ACCELERATION * dt;
  const target = Math.min(
    MAX_SPEED,
    distance / EASE_OUT,
    // 允许一步可刹停的速度。最后几像素仍按距离收敛，避免因取整停在底部上方。
    Math.max(change, Math.sqrt(2 * MAX_ACCELERATION * distance) - change),
  );
  const velocity = Math.max(motion.velocity - change, Math.min(motion.velocity + change, target));
  const top = Math.min(bottomOf(layout), position + ((motion.velocity + velocity) * dt) / 2);
  return { top, velocity };
}
