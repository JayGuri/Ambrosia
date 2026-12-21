import { NavLink, useNavigate } from 'react-router-dom'
import { useSession } from './session'
import { Logo } from '../components/ui'

const link = ({ isActive }) => `px-2 py-2 sm:px-3 text-sm ${isActive ? 'text-gold' : 'text-mute hover:text-ivory'}`
export function AppNav() {
  const { user, logout } = useSession()
  const nav = useNavigate()
  return (
    <header className="z-30 flex h-14 shrink-0 items-center justify-between border-b border-hair bg-ink/95 px-3 sm:px-5">
      <Logo compact />
      <nav aria-label="Main" className="flex items-center">
        <NavLink to="/app" end className={link}>Workspace</NavLink>
        <NavLink to="/app/archive" className={link}>Archive</NavLink>
        <NavLink to="/app/account" className={link}>Account</NavLink>
        <NavLink to="/methodology" className={`${link({ isActive: false })} hidden sm:block`}>Methodology</NavLink>
        <button className="px-2 py-2 text-sm text-mute hover:text-ivory sm:px-3" onClick={async () => { if (await logout()) nav('/') }} title={user?.email}>Sign out</button>
      </nav>
    </header>
  )
}
