import { useEffect, useState } from 'react';
import { onThemeChange } from './theme';

/** The current value of a custom property on <html>. */
export function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

/** Token values for code that needs a colour as a string, re-read when the theme changes. */
export function useThemeColors<K extends string>(names: Record<K, string>): Record<K, string> {
  const [, setChanges] = useState(0);
  useEffect(() => onThemeChange(() => setChanges(n => n + 1)), []);
  const entries = Object.entries(names) as [K, string][];
  return Object.fromEntries(entries.map(([key, name]) => [key, cssVar(name)])) as Record<K, string>;
}

const CHART_TOKENS = {
  muted: '--md-sys-color-outline', // the "how many games" bars behind a line
  green: '--chart-1', red: '--chart-2', blue: '--chart-3', purple: '--chart-4',
};

export const useChartColors = () => useThemeColors(CHART_TOKENS);
