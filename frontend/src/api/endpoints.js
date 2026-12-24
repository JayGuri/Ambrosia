import { api, ApiError } from './client'

const UUID = /^[0-9a-f-]{36}$/i
const FILE = /^[A-Za-z0-9._-]+$/
/** encodeURIComponent leaves '..' intact, so ids and file names are validated first. */
const seg = (id) => {
  if (!UUID.test(id)) throw new ApiError({ status: 404, code: 'not_found', message: 'We could not find that.' })
  return encodeURIComponent(id)
}
const TOKEN = /^[A-Za-z0-9_-]{20,43}$/ // share tokens (token_urlsafe), not UUIDs
const tokSeg = (t) => {
  if (!TOKEN.test(t)) throw new ApiError({ status: 404, code: 'not_found', message: 'This link is not valid.' })
  return t
}
const fileSeg = (n) => {
  if (!FILE.test(n) || n.includes('..')) throw new ApiError({ status: 404, code: 'not_found', message: 'We could not find that file.' })
  return encodeURIComponent(n)
}

export const auth = {
  me: () => api('/auth/me', { skip401: true }),
  providers: () => api('/auth/providers'),
  login: (b) => api('/auth/login', { method: 'POST', body: b, skip401: true }),
  signup: (b) => api('/auth/signup', { method: 'POST', body: b, skip401: true }),
  logout: () => api('/auth/logout', { method: 'POST', skip401: true }),
  update: (name) => api('/auth/me', { method: 'PATCH', body: { name } }),
  changePassword: (b) => api('/auth/password', { method: 'POST', body: b }),
  logoutAll: () => api('/auth/logout-all', { method: 'POST', skip401: true }),
  exportUrl: '/api/auth/me/export',
  deleteAccount: (b) => api('/auth/delete-account', { method: 'POST', body: b }),
  resetRequest: (email) => api('/auth/password-reset', { method: 'POST', body: { email }, skip401: true }),
  resetConfirm: (b) => api('/auth/password-reset/confirm', { method: 'POST', body: b, skip401: true }),
}
export const places = {
  search: (q, signal) => api('/places/search', { query: { q, limit: 6 }, signal }),
  lookup: (p, signal) => api('/places/lookup', { query: { osm_type: p.osm_type, osm_id: p.osm_id }, signal }),
}
export const osm = {
  queries: (kind, params, signal) => api('/osm/queries', { method: 'POST', body: { kind, params }, signal }),
  upload: (key, blob, signal) => api(`/osm/${key}`, { method: 'PUT', blob, signal }),
}
export const analyses = {
  create: (kind, params) => api('/analyses', { method: 'POST', body: { kind, params } }),
  list: (q = {}) => api('/analyses', { query: q }),
  get: (id, signal) => Promise.resolve().then(() => api(`/analyses/${seg(id)}`, { signal })),
  cancel: (id) => Promise.resolve().then(() => api(`/analyses/${seg(id)}/cancel`, { method: 'POST' })),
  remove: (id) => Promise.resolve().then(() => api(`/analyses/${seg(id)}`, { method: 'DELETE' })),
  share: (id) => Promise.resolve().then(() => api(`/analyses/${seg(id)}/share`, { method: 'POST' })),
  unshare: (id) => Promise.resolve().then(() => api(`/analyses/${seg(id)}/share`, { method: 'DELETE' })),
  fileUrl: (id, name) => `/api/analyses/${seg(id)}/files/${fileSeg(name)}`,
  json: async (id, name) => (await api(`/analyses/${seg(id)}/files/${fileSeg(name)}`, { raw: true })).json(),
}
export const shared = {
  get: (token) => Promise.resolve().then(() => api(`/shared/${tokSeg(token)}`, { skip401: true })),
  fileUrl: (token, name) => `/api/shared/${tokSeg(token)}/files/${fileSeg(name)}`,
}
export const forecast = { model: () => api('/forecast/model') }
export const billing = {
  plans: () => api('/billing/plans'),
  order: (plan) => api('/billing/orders', { method: 'POST', body: { plan } }),
  verify: (b) => api('/billing/verify', { method: 'POST', body: b }),
}
