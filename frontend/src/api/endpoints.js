import { api } from './client'

export const auth = {
  me: () => api('/auth/me', { skip401: true }),
  providers: () => api('/auth/providers'),
  login: (b) => api('/auth/login', { method: 'POST', body: b, skip401: true }),
  signup: (b) => api('/auth/signup', { method: 'POST', body: b, skip401: true }),
  logout: () => api('/auth/logout', { method: 'POST', skip401: true }),
  update: (name) => api('/auth/me', { method: 'PATCH', body: { name } }),
}
export const places = {
  search: (q, signal) => api('/places/search', { query: { q, limit: 6 }, signal }),
}
export const analyses = {
  create: (kind, params) => api('/analyses', { method: 'POST', body: { kind, params } }),
  list: (q = {}) => api('/analyses', { query: q }),
  get: (id, signal) => api(`/analyses/${id}`, { signal }),
  remove: (id) => api(`/analyses/${id}`, { method: 'DELETE' }),
  fileUrl: (id, name) => `/api/analyses/${id}/files/${name}`,
  json: async (id, name) => (await api(`/analyses/${id}/files/${name}`, { raw: true })).json(),
}
export const forecast = { model: () => api('/forecast/model') }
export const billing = {
  plans: () => api('/billing/plans'),
  order: (plan) => api('/billing/orders', { method: 'POST', body: { plan } }),
  verify: (b) => api('/billing/verify', { method: 'POST', body: b }),
}
