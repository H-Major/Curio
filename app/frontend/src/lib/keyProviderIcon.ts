const sharedBrands = new Map([
  ['alibaba-cn', 'alibaba'],
  ['alibaba-coding-plan-cn', 'alibaba'],
  ['alibaba-coding-plan', 'alibaba'],
  ['zhipuai-coding-plan', 'zhipuai'],
  ['zai-coding-plan', 'zai'],
  ['moonshotai-cn', 'moonshotai'],
  ['minimax-cn', 'minimax'],
  ['siliconflow-cn', 'siliconflow'],
  ['opencode-go', 'opencode'],
  ['stepfun-ai', 'stepfun'],
  ['amazon-bedrock-us-east-1', 'amazon-bedrock'],
]);

// Keep URLs separate from the model and Harness inventories. The browser fetches only used icons.
const assets = import.meta.glob<string>('../assets/icons/providers/{,light/,dark/}*.svg', {
  eager: true,
  query: '?url&no-inline',
  import: 'default',
});

const directory = '../assets/icons/providers/';

export function keyProviderBrand(provider: string): string {
  return sharedBrands.get(provider) ?? provider;
}

export function keyProviderIconAsset(brand: string, theme: 'light' | 'dark'): string {
  return (
    assets[directory + theme + '/' + brand + '.svg'] ??
    assets[directory + brand + '.svg'] ??
    assets[directory + theme + '/custom.svg']
  );
}
