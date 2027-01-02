export const officialWebsite = 'https://chat.curio.net.cn/';
const relayHost = 'link.curio.net.cn';
export const defaultRelayOrigin = `https://${relayHost}`;
export const defaultRelayConnectUrl = `${defaultRelayOrigin}/connect`;
export const author = { name: 'Glenn', login: 'H-Major' };
export const authorProfile = `https://github.com/${author.login}`;
export const repository = `${authorProfile}/Curio`;
export const localRecoveryGuide =
  repository + '/blob/main/app/backend/README.md#离线重置本地访问密码';
export const deploymentGuide = `${repository}#快速开始`;

// The official landing page and relay use separate hosts. Self-hosted sites use one.
export function portalLinks(hostname: string) {
  return {
    connect: hostname === 'chat.curio.net.cn' ? defaultRelayConnectUrl : '/connect',
    home: hostname === relayHost ? officialWebsite : '/',
  };
}

// The published downloads can lag behind the running app version.
export const downloadRelease = { version: '0.5.14', prerelease: false };

export function releaseAsset(suffix: string, version: string): string {
  return `${repository}/releases/download/v${version}/Curio-${version}-${suffix}`;
}
