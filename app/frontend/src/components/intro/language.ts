import { inject, provide, ref, type InjectionKey, type Ref } from 'vue';
import { displayTextKey } from '@/lib/displayText';
import translations from './en.json';

const preference = 'curio.intro.language';
const languageKey: InjectionKey<Ref<boolean>> = Symbol('introEnglish');
const messages: Record<string, string> = translations;

export function useIntroEnglish() {
  return inject(languageKey, ref(false));
}

export function provideIntroLanguage() {
  const english = ref(false);
  try {
    english.value = localStorage.getItem(preference) === 'en';
  } catch {
    // Storage may be disabled in private browsing.
  }
  function toggleLanguage() {
    english.value = !english.value;
    try {
      localStorage.setItem(preference, english.value ? 'en' : 'zh-CN');
    } catch {
      // The selection still applies to this page.
    }
  }
  function tr(text: string) {
    return translateIntro(text, english.value);
  }
  provide(languageKey, english);
  provide(displayTextKey, tr);
  return { english, toggleLanguage, tr };
}

export function translateIntro(text: string, english: boolean) {
  return english && Object.hasOwn(messages, text) ? messages[text] : text;
}
