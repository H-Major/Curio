export function touch(
  target: Element,
  type: string,
  x: number,
  y = 100,
  time = 0,
  cancelable = true,
) {
  const point = { identifier: 1, clientX: x, clientY: y } as Touch;
  const event = new TouchEvent(type, {
    touches: type === 'touchend' ? [] : [point],
    changedTouches: [point],
    bubbles: true,
    cancelable,
  });
  Object.defineProperty(event, 'timeStamp', { value: time });
  target.dispatchEvent(event);
  return event;
}
