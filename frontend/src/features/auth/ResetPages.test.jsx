import { afterEach, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { ForgotPassword } from './ResetPages'

afterEach(() => vi.unstubAllGlobals())
const open = (password_reset) => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({ google: true, password_reset }) }))
  render(<MemoryRouter><ForgotPassword /></MemoryRouter>)
}

it('never promises a reset link the site cannot send', async () => {
  open(false)
  expect(await screen.findByText(/cannot send reset links/)).toBeInTheDocument()
  expect(screen.queryByRole('button')).toBeNull()
})
it('offers the form when email works', async () => {
  open(true)
  expect(await screen.findByRole('button', { name: 'Email me a link' })).toBeInTheDocument()
})
