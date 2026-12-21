const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/
export function validateAuth({ email, password }, mode) {
  const e = {}
  if (!EMAIL.test((email || '').trim())) e.email = 'Enter a valid email address.'
  if (!password) e.password = 'Enter your password.'
  else if (mode === 'signup' && password.length < 10) e.password = 'Use at least 10 characters.'
  return e
}
