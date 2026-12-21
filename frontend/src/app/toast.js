import { create } from 'zustand'
let n = 0
export const useToasts = create((set) => ({
  items: [],
  push: (message, tone = 'info') => {
    const id = ++n
    set((s) => ({ items: [...s.items, { id, message, tone }] }))
    setTimeout(() => set((s) => ({ items: s.items.filter((t) => t.id !== id) })), 5000)
  },
  dismiss: (id) => set((s) => ({ items: s.items.filter((t) => t.id !== id) })),
}))
export const toast = (m, tone) => useToasts.getState().push(m, tone)
