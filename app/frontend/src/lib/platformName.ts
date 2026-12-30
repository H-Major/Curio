const platformNames = new Map([
  ['linux', 'Linux'],
  ['wsl2', 'Linux (WSL2)'],
  ['darwin', 'macOS'],
  ['macos', 'macOS'],
  ['win32', 'Windows'],
  ['windows', 'Windows'],
]);

export function platformName(platform: string): string {
  return platformNames.get(platform.trim().toLowerCase()) ?? platform;
}
