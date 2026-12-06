import type { TacticCardType, TacticPractice } from '../types';
import { NO_CLEAR_THEME, themeLabel } from './tacticThemes';

/** After solving: what the card asked and what was played in the game. `cardType` lets the
 * teaching card word it by outcome (find for missed, avoid for allowed). */
export function gameNote(t: TacticPractice, cardType: TacticCardType = t.card_type): string {
  if (cardType === 'find') return `In the game you played ${t.played_san} instead.`;
  if (cardType === 'spot') return `This came after your ${t.played_san} in the game.`;
  return `In the game you played ${t.played_san}, which allowed a tactic.`;
}

/** An explanation as its own sentence: every form (a theme's, "Your move allowed …",
 * "Best was …") starts with a capital or a move and has no final stop. */
export function asSentence(text: string): string {
  const trimmed = text.trim();
  return /[.!?]$/.test(trimmed) ? trimmed : `${trimmed}.`;
}

/** The theme chips' labels. On the opponent's tactic (spot, avoid, an allowed teaching card)
 * each says so (teach-first.md, T3). */
export function themeChips(t: TacticPractice, theirs: boolean): string[] {
  const labels = t.themes.length ? t.themes.map((th) => themeLabel(th)) : [NO_CLEAR_THEME];
  return theirs ? labels.map((l) => `Their tactic: ${l}`) : labels;
}
