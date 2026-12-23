/** 侧栏和消息翻页在同一次触摸中锁定相同的方向。轻微抖动先留给点按。 */
export function touchAxis(dx: number, dy: number) {
  if (Math.max(Math.abs(dx), Math.abs(dy)) < 8) return;
  return Math.abs(dx) > Math.abs(dy) * 1.4 ? 'horizontal' : 'vertical';
}
