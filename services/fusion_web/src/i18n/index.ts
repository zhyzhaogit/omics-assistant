import { useCallback } from 'react';
import { useOmicsStore } from '../store/useOmicsStore';
import { zh } from './zh';
import { en } from './en';

export type Locale = 'zh' | 'en';
export type I18nKey = keyof typeof zh;

const translations: Record<Locale, Record<I18nKey, string>> = {
  zh,
  en,
};

export function translate(locale: Locale, key: I18nKey, values: Record<string, string | number> = {}): string {
  const template = String(translations[locale][key] ?? translations.zh[key]);
  return Object.entries(values).reduce<string>(
    (text, [name, value]) => text.split(`{${name}}`).join(String(value)),
    template,
  );
}

export function useI18n() {
  const locale = useOmicsStore((state) => state.locale);
  const setLocale = useOmicsStore((state) => state.setLocale);
  const toggleLocale = useOmicsStore((state) => state.toggleLocale);
  const t = useCallback(
    (key: I18nKey, values?: Record<string, string | number>) => translate(locale, key, values),
    [locale],
  );
  return {
    locale,
    setLocale,
    toggleLocale,
    t,
  };
}
