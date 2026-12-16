import { create } from 'zustand'

export interface Toast {
  id: number
  tone: 'info' | 'good' | 'bad'
  text: string
}

interface ToastStore {
  items: Toast[]
  push(text: string, tone?: Toast['tone']): void
  dismiss(id: number): void
}

let seq = 0
export const useToasts = create<ToastStore>((set, get) => ({
  items: [],
  push: (text, tone = 'info') => {
    const id = ++seq
    set({ items: [...get().items, { id, tone, text }].slice(-4) })
    setTimeout(() => get().dismiss(id), 5000)
  },
  dismiss: (id) => set({ items: get().items.filter((t) => t.id !== id) }),
}))
