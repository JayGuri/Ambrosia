import { create } from 'zustand'
import { auth } from '../api/endpoints'
import { onUnauthorized } from '../api/client'
import { toast } from './toast'

const HINT = 'ambrosia_hint' // non-secret flag: 'a session probably exists'. Avoids a 401 for first-time visitors.
const hint = (on) => { try { on ? localStorage.setItem(HINT, '1') : localStorage.removeItem(HINT) } catch { /* private mode */ } }
export const hasHint = () => { try { return !!localStorage.getItem(HINT) } catch { return false } }

/** status: 'idle' (not asked yet) | 'loading' | 'authed' | 'anon' | 'offline' (server unreachable). The cookie is the only credential; we never decode tokens. */
export const useSession = create((set, get) => ({
  status: 'idle',
  user: null,
  async load() {
    if (get().status === 'loading') return
    set({ status: 'loading' })
    try {
      const { user } = await auth.me()
      hint(true)
      set({ user, status: 'authed' })
    } catch (e) {
      // Only a 401 means signed out. A restart, outage or dropped connection keeps the hint and offers a retry,
      // instead of bouncing a signed-in user to the login page.
      if (e?.status === 401) { hint(false); set({ user: null, status: 'anon' }) } else set({ user: null, status: 'offline' })
    }
  },
  /** Re-read the user (e.g. today's usage) without the loading state that would flash the route guard. */
  async refresh() {
    if (get().status !== 'authed') return
    try { const { user } = await auth.me(); set({ user }) } catch { /* keep what we have; a 401 is handled globally */ }
  },
  setUser: (user) => { if (!user) return get().clear(); hint(true); set({ user, status: 'authed' }) },
  /** `left`: the person chose to leave (signed out, deleted the account), so the guard shows the home page, not a login prompt. */
  clear: (left = true) => { hint(false); set({ user: null, status: 'anon', left }) },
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
    useSession.getState().clear(false)
    // RequireAuth performs the redirect to /login?next= on the status change.
  }
})
