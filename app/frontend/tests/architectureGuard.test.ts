// @vitest-environment node
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative, resolve, sep } from 'node:path';
import { describe, expect, it } from 'vitest';

const SRC_DIR = resolve(__dirname, '../src');

function collectFiles(dir: string, exts: string[]): string[] {
  const results: string[] = [];
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    const stat = statSync(full);
    if (stat.isDirectory()) {
      results.push(...collectFiles(full, exts));
    } else if (exts.some((ext) => full.endsWith(ext))) {
      results.push(full);
    }
  }
  return results;
}

describe('architecture layering & design token constraints', () => {
  it('engine layer is pure TypeScript with zero Vue, Pinia, or API imports', () => {
    const files = collectFiles(join(SRC_DIR, 'engine'), ['.ts']);
    expect(files.length).toBeGreaterThan(0);
    for (const file of files) {
      const content = readFileSync(file, 'utf-8');
      expect(content, `${file} must not import vue`).not.toMatch(/from\s+['"]vue['"]/);
      expect(content, `${file} must not import pinia`).not.toMatch(/from\s+['"]pinia['"]/);
      expect(content, `${file} must not import @/api`).not.toMatch(/from\s+['"]@\/api/);
      expect(content, `${file} must not import @/stores`).not.toMatch(/from\s+['"]@\/stores/);
    }
  });

  it('components layer avoids API imports and uses design tokens for application colors', () => {
    const files = collectFiles(join(SRC_DIR, 'components'), ['.vue', '.ts']);
    expect(files.length).toBeGreaterThan(0);
    const hexColorRegex = /#[0-9a-fA-F]{3,8}\b/;
    for (const file of files) {
      const content = readFileSync(file, 'utf-8');
      // Components may interpret typed API errors. Requests belong to the store layer.
      expect(content, `${file} must not import @/api directly`).not.toMatch(
        /from\s+['"]@\/api\/(?!errors['"])/,
      );
      const component = relative(join(SRC_DIR, 'components'), file).split(sep).join('/');
      // The landing-page demos and the project color chooser declare their own sample palettes.
      if (!component.startsWith('intro/') && component !== 'layout/ProjectColorMenu.vue') {
        expect(content, `${file} must not hardcode hex colors`).not.toMatch(hexColorRegex);
      }
    }
  });

  it('stores never import components or depend on the mock transport', () => {
    const files = collectFiles(join(SRC_DIR, 'stores'), ['.ts']);
    expect(files.length).toBeGreaterThan(0);
    for (const file of files) {
      const content = readFileSync(file, 'utf-8');
      expect(content, `${file} must not import components`).not.toMatch(/from\s+['"]@\/components/);
      expect(content, `${file} must not know about mockServer`).not.toMatch(/mockServer|VITE_USE_MOCK/);
    }
  });
});
