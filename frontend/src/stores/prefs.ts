import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import type { ScorePreset } from '../types/contracts'
import type { Weights } from '../lib/score'

export type Theme = 'dark' | 'light'

interface PrefsStore {
  theme: Theme
  /** Preset id, or 'custom' once any weight has been edited. */
  presetId: string
  /** Null until the user changes something; the effective default then comes from meta (balanced preset). */
  weights: Weights | null
  navCollapsed: boolean
  setTheme(t: Theme): void
  toggleTheme(): void
  setPreset(preset: ScorePreset): void
  setWeight(category: string, value: number, current: Weights): void
  resetWeights(): void
  setNavCollapsed(v: boolean): void
}

export const usePrefs = create<PrefsStore>()(
  persist(
    (set, get) => ({
      theme: 'dark',
      presetId: 'balanced',
      weights: null,
      navCollapsed: false,
      setTheme: (theme) => set({ theme }),
      toggleTheme: () => set({ theme: get().theme === 'dark' ? 'light' : 'dark' }),
      setPreset: (preset) => set({ presetId: preset.id, weights: { ...preset.weights } }),
      setWeight: (category, value, current) =>
        set({ presetId: 'custom', weights: { ...current, [category]: Math.max(0, value) } }),
      resetWeights: () => set({ presetId: 'balanced', weights: null }),
      setNavCollapsed: (navCollapsed) => set({ navCollapsed }),
    }),
    { name: 'polsim.prefs', version: 1 },
  ),
)
