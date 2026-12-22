import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import AuthForm from './AuthForm'
import { validateAuth } from './validate'

afterEach(() => vi.unstubAllGlobals())
const json = (status, body) => ({ ok: status < 400, status, json: async () => body })

describe('validateAuth', () => {
  it('requires a valid email and 10+ char password on signup', () => {
    expect(validateAuth({ email: 'nope', password: 'short' }, 'signup')).toEqual({ email: expect.any(String), password: 'Use at least 10 characters.' })
    expect(validateAuth({ email: 'a@b.co', password: '1234567890' }, 'signup')).toEqual({})
  })
  it('does not enforce length on login', () => expect(validateAuth({ email: 'a@b.co', password: 'x' }, 'login')).toEqual({}))
})

describe('<AuthForm mode=signup>', () => {
  it('shows inline errors and submits nothing when invalid', async () => {
    const f = vi.fn().mockResolvedValue(json(200, { google: false })); vi.stubGlobal('fetch', f)
    render(<MemoryRouter><AuthForm mode="signup" /></MemoryRouter>)
    await userEvent.type(screen.getByLabelText('Email'), 'bad')
    await userEvent.type(screen.getByLabelText('Password'), 'short')
    await userEvent.click(screen.getByRole('button', { name: 'Create account' }))
    expect(await screen.findByText('Enter a valid email address.')).toBeInTheDocument()
    expect(screen.getByText('Use at least 10 characters.')).toBeInTheDocument()
    expect(f.mock.calls.some(([u]) => u.includes('/auth/signup'))).toBe(false)
  })
  it('shows server field errors per field', async () => {
    vi.stubGlobal('fetch', vi.fn((u) => Promise.resolve(u.includes('signup')
      ? json(409, { error: { code: 'conflict', message: 'Taken.', details: { fields: { email: 'Email already registered.' } } } }) : json(200, { google: false }))))
    render(<MemoryRouter><AuthForm mode="signup" /></MemoryRouter>)
    await userEvent.type(screen.getByLabelText('Email'), 'a@b.co')
    await userEvent.type(screen.getByLabelText('Password'), 'longenough1')
    await userEvent.click(screen.getByRole('button', { name: 'Create account' }))
    await waitFor(() => expect(screen.getByText('Email already registered.')).toBeInTheDocument())
  })
  it('shows Google only when the provider is enabled', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(200, { google: true })))
    render(<MemoryRouter initialEntries={['/login?next=%2Fapp%2Farchive']}><AuthForm mode="login" /></MemoryRouter>)
    await waitFor(() => expect(screen.getByRole('link', { name: 'Continue with Google' }).parentElement).not.toHaveClass('invisible'))
    expect(screen.getByRole('link', { name: 'Continue with Google' })).toHaveAttribute('href', '/api/auth/google/start?next=%2Fapp%2Farchive')
  })
})
