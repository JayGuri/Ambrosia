import { useEffect, useState } from 'react'
import { NavLink, useLocation, useNavigate } from 'react-router-dom'
import { useSession } from './session'
import { Logo } from '../components/ui'

const link = ({ isActive }) => `px-2 py-2 sm:px-3 text-sm ${isActive ? 'text-gold' : 'text-mute hover:text-ivory'}`
export function AppNav() {
  const { user, logout } = useSession()
  const nav = useNavigate()
  const loc = useLocation()
  const [menu, setMenu] = useState(false)
  useEffect(() => { setMenu(false) }, [loc.pathname])
  useEffect(() => { if (!menu) return; const k = (e) => e.key === 'Escape' && setMenu(false); window.addEventListener('keydown', k); return () => window.removeEventListener('keydown', k) }, [menu])
  const signOut = async () => { if (await logout()) nav('/') }
  const items = [['/app', 'Workspace', true], ['/app/archive', 'Archive'], ['/app/account', 'Account'], ['/methodology', 'Methodology']]
  return (
    <header className="z-30 flex h-14 shrink-0 items-center justify-between border-b border-hair bg-ink/95 px-3 sm:px-5">
      <Logo compact />
      <nav aria-label="Main" className="hidden items-center sm:flex">
        {items.map(([to, l, end]) => <NavLink key={to} to={to} end={end} className={link}>{l}</NavLink>)}
        <button className="px-3 py-2 text-sm text-mute hover:text-ivory" onClick={signOut} title={user?.email}>Sign out</button>
      </nav>
      <div className="relative sm:hidden">
        <button className="min-h-[44px] px-3 text-sm text-ivory" aria-expanded={menu} aria-controls="mobile-menu" onClick={() => setMenu(!menu)}>{menu ? 'Close' : 'Menu'}</button>
        {menu && (
          <nav id="mobile-menu" aria-label="Main" className="panel absolute right-0 top-12 z-40 flex w-52 flex-col py-2">
            {items.map(([to, l, end]) => <NavLink key={to} to={to} end={end} className={({ isActive }) => `px-4 py-3 text-sm ${isActive ? 'text-gold' : 'text-ivory'}`}>{l}</NavLink>)}
            <button className="px-4 py-3 text-left text-sm text-mute" onClick={signOut}>Sign out <span className="block truncate text-xs text-faint">{user?.email}</span></button>
          </nav>
        )}
      </div>
    </header>
  )
}
