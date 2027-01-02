import { describe, expect, it } from 'vitest';
import { modelInitial, modelIconUrl, resolveModelIcon } from '@/lib/modelIcon';
import sources from '@/assets/icons/models/sources.json';

describe('model icons', () => {
  it('uses the display initial or M when no model name is available', () => {
    expect(modelInitial({ label: ' nova', native_id: 'other' })).toBe('N');
    expect(modelInitial({ native_id: 'provider/星河' })).toBe('星');
    for (const model of [null, undefined, '  ', {}, 'oc:123:provider/name', '---']) {
      expect(modelInitial(model)).toBe('M');
    }
  });

  it.each([
    ['OpenRouter/Google/Gemini-4-Argon:batch', 'gemini'],
    ['global.anthropic.claude-sonnet-5-6', 'claude'],
    ['Anthropic: Claude Fable 5.2 (batch)', 'claude'],
    ['ＧＰＴ＿６．３　Ａｓｔｒａ', 'chatgpt'],
    ['GPT-5.3-Codex-Spark', 'chatgpt'],
    ['Muse Spark 1.3', 'meta'],
    ['讯飞星火 X1', 'spark'],
    ['DeepSeek-R1-Distill-Qwen-32B', 'deepseek'],
    ['router/Qwen4-DeepSeek-R1', 'qwen'],
    ['Llama-3.1-Nemotron-70B', 'nvidia'],
    ['Qwen3.8-Flash', 'qwen'],
    ['通义千问 4 Max', 'qwen'],
    ['Z.ai: GLM-5.4', 'zhipu'],
    ['openai/o3-mini', 'chatgpt'],
    ['OpenAI: Codex Mini Latest', 'chatgpt'],
    ['opencode-go/kimi-k3.2-flash', 'kimi'],
    ['MiniMax-M4', 'minimax'],
    ['Hy4.1-Flash', 'hunyuan'],
    ['Xiaomi/MiMo-V2.6-Pro', 'mimo'],
    ['LongCat 2.5 Free', 'longcat'],
    ['SubQ Savant 1.5', 'subq'],
    ['system.ai.gemini-helium', 'gemini'],
    ['morph-kimik31', 'kimi'],
    ['DeepSeek V4.1 Flash (OpenAI / Zen)', 'deepseek'],
    ['Gemma-4-31B-Claude-4.6-Opus-Reasoning-Distilled', 'gemma'],
    ['DeepSeek-R1-Distill-Llama-70B', 'deepseek'],
    ['MiniCPM-V-4.7-1B', 'openbmb'],
    ['Recursive/Flint-v1.1:free', 'recursive'],
    ['RicursiveAI/Ripple-65B-Preview', 'ricursiveai'],
    ['Inkling-2-Small', 'thinkingmachines'],
  ])('resolves %s to %s', (name, key) => {
    expect(resolveModelIcon(name)).toBe(key);
  });

  it('uses the native model before the display label, never the connection or selector', () => {
    const row = {
      id: 'oc:opaque:free:free:provider/deepseek-v4',
      connection_label: 'Claude',
      label: 'Unlisted（Claude）',
    };
    expect(resolveModelIcon(row)).toBe('default');
    expect(resolveModelIcon({ ...row, native_id: 'custom/gpt-6.2-sol', label: 'Qwen4' })).toBe(
      'chatgpt',
    );
    expect(resolveModelIcon({ ...row, native_id: 'custom/v1', label: 'Qwen4 Max（Claude）' })).toBe(
      'qwen',
    );
    expect(resolveModelIcon({ native_id: 'openrouter/auto', label: 'GPT-6' })).toBe('default');
  });

  it.each([
    undefined,
    null,
    '',
    '  ',
    'auto',
    'openrouter/free',
    'gemini/auto',
    'Crux Alpha Free',
    'oc:123:free:free:provider/gpt-6',
    'iceman-contributor-free',
    'o10',
    'gpt4all',
    'notgpt-6',
    'stepwise',
    'sparkle',
    'flying',
    'deepseeker',
    'Qwenish',
    'glmnet',
    'unknown (GPT-6)',
    'constructor',
    '__proto__',
  ])('uses the default for %s', (value) => {
    expect(resolveModelIcon(value)).toBe('default');
  });

  it('resolves real SVGs in both themes, including the default', () => {
    for (const theme of ['light', 'dark'] as const) {
      expect(modelIconUrl('unknown', theme)).toContain('/' + theme + '/default.svg');
      expect(modelIconUrl('Gemini Helium', theme)).toContain('/' + theme + '/gemini.svg');
      const assets = import.meta.glob('../../src/assets/icons/models/*/*.svg');
      const files = Object.keys(assets).filter((file) => file.includes('/' + theme + '/'));
      expect(files.map((path) => path.split('/').pop()).sort()).toEqual(
        Object.keys(sources)
          .map((name) => name + '.svg')
          .sort(),
      );
    }
  });
});
