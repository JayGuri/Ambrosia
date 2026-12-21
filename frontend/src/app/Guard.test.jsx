import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { RequireAuth, safeNext } from './Guard'
import { useSession } from './session'

const Where = () => <p>at {useLocation().pathname + useLocation().search}</p>
const setup = (path) => render(
  <MemoryRouter initialEntries={[path]}>
    <Routes>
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
  it('waits while the session loads', () => {
    useSession.setState({ status: 'loading', user: null })
    setup('/app')
    expect(screen.queryByText('secret')).toBeNull()
  })
  it('only accepts same-origin next paths', () => {
    expect(safeNext('//evil.com')).toBe('/app')
    expect(safeNext('https://evil.com')).toBe('/app')
    expect(safeNext('/app/archive')).toBe('/app/archive')
  })
})
