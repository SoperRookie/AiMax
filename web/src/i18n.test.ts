import {afterEach, describe, expect, it} from 'vitest';
import {resolveLang, setLang, t, tl, TRANSLATIONS} from './i18n';

afterEach(() => setLang('en'));

describe('i18n', () => {
  it('prefers a stored language, then the browser language', () => {
    expect(resolveLang('zh', 'en-US')).toBe('zh');
    expect(resolveLang('en', 'zh-CN')).toBe('en');
    expect(resolveLang(null, 'zh-CN')).toBe('zh');
    expect(resolveLang('fr', 'en-US')).toBe('en');
    expect(resolveLang(null, undefined)).toBe('en');
  });

  it('picks Japanese from a stored choice or the browser language', () => {
    expect(resolveLang('ja', 'en-US')).toBe('ja');
    expect(resolveLang(null, 'ja-JP')).toBe('ja');
    setLang('ja');
    expect(t('Settings')).toBe('設定');
    expect(tl('Scene 2 · Shot 1 · Storyboard')).toBe('シーン 2 · ショット 1 · 絵コンテ');
  });

  it('keeps every language table on the same keys and placeholders', () => {
    const placeholders = (text: string) => (text.match(/\{\w+\}/g) || []).sort().join();
    const reference = Object.keys(TRANSLATIONS.zh).sort();
    for (const [lang, entries] of Object.entries(TRANSLATIONS)) {
      expect(Object.keys(entries).sort(), lang).toEqual(reference);
      for (const [source, translated] of Object.entries(entries)) {
        expect(placeholders(translated), `${lang}: ${source}`).toBe(placeholders(source));
      }
    }
  });

  it('returns the English source string in English and for unknown strings', () => {
    expect(t('Settings')).toBe('Settings');
    setLang('zh');
    expect(t('Settings')).toBe('设置');
    expect(t('Some string nobody translated')).toBe('Some string nobody translated');
  });

  it('fills placeholders in both languages', () => {
    expect(t('{n}% context', {n: 12})).toBe('12% context');
    setLang('zh');
    expect(t('{n}% context', {n: 12})).toBe('上下文 12%');
  });

  it('translates runtime labels part by part and keeps unknown parts', () => {
    expect(tl('Scene 2 · Shot 1 · Storyboard')).toBe('Scene 2 · Shot 1 · Storyboard');
    setLang('zh');
    expect(tl('Scene 2 · Shot 1 · Storyboard')).toBe('场景 2 · 镜头 1 · 分镜');
    expect(tl('Alice · Front View')).toBe('Alice · Front View');
    expect(tl('Completed')).toBe('已完成');
  });
});
