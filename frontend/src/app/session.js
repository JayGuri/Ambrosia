import { create } from 'zustand'
import { auth } from '../api/endpoints'
import { onUnauthorized } from '../api/client'

/** status: 'loading' | 'authed' | 'anon'. The cookie is the only credential; we never decode tokens. */
export const useSession = create((set, get) => ({
  status: 'loading',
  user: null,
  async load() {
    try {
      const { user } = await auth.me()
      set({ user, status: 'authed' })
    } catch {
      set({ user: null, status: 'anon' })
    }
  },
  setUser: (user) => set({ user, status: 'authed' }),
  clear: () => set({ user: null, status: 'anon' }),
  async logout() {
    try { await auth.logout() } catch { /* cookie may already be gone */ }
    get().clear()
  },
}))

onUnauthorized(() => {
  if (useSession.getState().status === 'authed') {
    useSession.getState().clear()
    // RequireAuth performs the redirect to /login?next= on the status change.
  }
})
