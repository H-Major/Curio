// The Performance panel is the only consumer. Keep one entry per phase and
// never put a route, account, branch or request identifier in the timeline.
type Phase = 'directory' | 'settings' | 'readable' | 'editable';

export function measureRemote(phase: Phase, start: number) {
  if (typeof performance.measure !== 'function' || document.hidden) return;
  const name = 'curio.' + phase;
  try {
    performance.clearMeasures(name);
    performance.measure(name, { start });
  } catch {
    // Older WebViews may lack User Timing Level 3. Diagnostics are optional.
  }
}
