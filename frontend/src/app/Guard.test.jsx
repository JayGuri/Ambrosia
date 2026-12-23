import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { RequireAuth, safeNext } from './Guard'
import { useSession } from './session'
import { auth } from '../api/endpoints'

const Where = () => <p>at {useLocation().pathname + useLocation().search}</p>
const setup = (path) => render(
  <MemoryRouter initialEntries={[path]}>
    <Routes>
      <Route path="/" element={<Where />} />
      <Route path="/login" element={<Where />} />
      <Route path="/app" element={<RequireAuth />}><Route index element={<p>secret</p>} /></Route>
    </Routes>
  </MemoryRouter>,
)

describe('RequireAuth', () => {
  it('redirects anonymous users to /login?next=', () => {
    useSession.setState({ status: 'anon', user: null })
    setup('/app')
    expect(screen.getByText(/at \/login\?next=%2Fapp/)).toBeInTheDocument()
  })
  it('renders the route for authed users', () => {
    useSession.setState({ status: 'authed', user: { id: '1' } })
    setup('/app')
    expect(screen.getByText('secret')).toBeInTheDocument()
  })
  it('treats clearing the user as signing out (account deleted, signed out everywhere)', () => {
    useSession.setState({ status: 'authed', user: { id: '1' } })
    useSession.getState().setUser(null)
    expect(useSession.getState().status).toBe('anon')
    setup('/app')
    expect(screen.getByText('at /')).toBeInTheDocument() // home, not a login prompt
    expect(useSession.getState().left).toBe(false)
  })
  it('waits while the session loads', () => {
    useSession.setState({ status: 'loading', user: null })
    setup('/app')
    expect(screen.queryByText('secret')).toBeNull()
  })
  it('offers a retry instead of a login redirect when the server is unreachable', () => {
    useSession.setState({ status: 'offline', user: null })
    setup('/app')
    expect(screen.getByRole('button', { name: /try again/i })).toBeInTheDocument()
    expect(screen.queryByText(/at \/login/)).toBeNull()
  })
  it('only accepts same-origin next paths', () => {
    expect(safeNext('//evil.com')).toBe('/app')
    expect(safeNext('https://evil.com')).toBe('/app')
    expect(safeNext('/app/archive')).toBe('/app/archive')
  })
})

describe('session.load', () => {
  afterEach(() => vi.restoreAllMocks())
  it('treats only a 401 as signed out', async () => {
    vi.spyOn(auth, 'me').mockRejectedValueOnce(Object.assign(new Error('boom'), { status: 500 }))
    useSession.setState({ status: 'idle', user: null })
    await useSession.getState().load()
    expect(useSession.getState().status).toBe('offline')
    vi.spyOn(auth, 'me').mockRejectedValueOnce(Object.assign(new Error('no'), { status: 401 }))
    await useSession.getState().load()
    expect(useSession.getState().status).toBe('anon')
  })
})
