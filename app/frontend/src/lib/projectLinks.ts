export const author = { name: 'Glenn', login: 'H-Major' };
export const authorProfile = `https://github.com/${author.login}`;
export const repository = `${authorProfile}/Curio`;
export const adminRecoveryGuide =
  repository + '/blob/main/app/backend/README.md#离线重置唯一管理员密码';
export const deploymentGuide = `${repository}#快速开始`;

// The published downloads can lag behind the running app version.
export const downloadRelease = { version: '0.4.6', prerelease: false };

export function releaseAsset(suffix: string): string {
  const { version } = downloadRelease;
  return `${repository}/releases/download/v${version}/Curio-${version}-${suffix}`;
}
