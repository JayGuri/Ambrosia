import { create } from 'zustand'
import { auth } from '../api/endpoints'
import { onUnauthorized } from '../api/client'
import { toast } from './toast'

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
  /** Resolves true when signed out. Only 401 counts as already signed out; any other failure keeps the session. */
  async logout() {
    try { await auth.logout() } catch (e) {
      if (e?.status !== 401) { toast('Sign-out failed. Please retry.', 'error'); return false }
    }
    get().clear()
    return true
  },
}))

onUnauthorized(() => {
  if (useSession.getState().status === 'authed') {
    useSession.getState().clear()
    // RequireAuth performs the redirect to /login?next= on the status change.
  }
})
