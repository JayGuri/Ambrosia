import { test, expect } from '@playwright/test'

// Offline smoke: auth endpoints are stubbed at the network layer so no backend is needed.
test.beforeEach(async ({ page }) => {
  await page.route('**/api/auth/me', (r) => r.fulfill({ status: 401, json: { error: { code: 'unauthorized', message: 'Sign in.' } } }))
  await page.route('**/api/auth/providers', (r) => r.fulfill({ json: { google: false } }))
  await page.route('**/api/billing/plans', (r) => r.fulfill({ json: { enabled: false, plans: [{ id: 'free', name: 'Free', price_inr: 0, daily_analyses: 5, features: ['All four analyses'] }] } }))
})

test('landing loads', async ({ page }) => {
  const errors = []; page.on('console', (m) => m.type() === 'error' && errors.push(m.text()))
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'AMBROSIA', level: 1 })).toBeVisible()
  await expect(page.getByText('Four questions that matter in a flood.')).toBeVisible()
  expect(errors).toEqual([])
})
test('login validates inline', async ({ page }) => {
  await page.goto('/login')
  await page.getByLabel('Email').fill('nope')
  await page.getByLabel('Password').fill('x')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByText('Enter a valid email address.')).toBeVisible()
})
test('unauthenticated /app redirects to login with next', async ({ page }) => {
  await page.goto('/app')
  await expect(page).toHaveURL(/\/login\?next=%2Fapp$/)
})
test('unknown route shows 404', async ({ page }) => {
  await page.goto('/nope')
  await expect(page.getByRole('heading', { name: 'Off the map' })).toBeVisible()
})
