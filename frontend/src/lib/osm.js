import { osm } from '../api/endpoints'

// OpenStreetMap's Overpass servers ration requests per internet address, and the server shares its address with other
// sites on the same host: roads that take a browser seconds can take it minutes. So the visitor's browser downloads
// them and hands them over. The server checks them, and downloads whatever is missing itself.
// The first host is asked twice: "429 too many requests" clears within seconds.
const HOSTS = ['https://overpass-api.de/api/interpreter', 'https://overpass.kumi.systems/api/interpreter', 'https://overpass-api.de/api/interpreter']
const PAUSE = 5000
const MAX_GZIP = 16 * 1024 * 1024 // mirrors MAX_GZIP in backend/app/routers/osm.py

/** Overload arrives as an error page, and a timeout as a normal reply whose last lines say the data is partial. */
export function complete(bytes) {
  const tail = new TextDecoder().decode(bytes.slice(-2000)).trimEnd()
  return new TextDecoder().decode(bytes.slice(0, 200)).trimStart().startsWith('{') && tail.endsWith('}') && !tail.includes('runtime error')
}

async function ask(query, signal) {
  let busy = false
  for (const [i, url] of HOSTS.entries()) {
    if (i === 2 && !busy) break
    try {
      if (i === 2) await new Promise((r) => setTimeout(r, PAUSE))
      const r = await fetch(url, { method: 'POST', body: new URLSearchParams({ data: query }), signal: AbortSignal.any([signal, AbortSignal.timeout(40000)]) })
      if (r.status === 429) busy ||= i === 0
      if (!r.ok) continue
      const bytes = await r.arrayBuffer()
      if (complete(bytes)) return bytes
    } catch (e) { if (signal.aborted) throw e }
  }
  throw new Error('no map server answered')
}
const gzip = (bytes) => new Response(new Response(bytes).body.pipeThrough(new CompressionStream('gzip'))).blob()

/** Download the map data an analysis needs and give it to the server. Never fails: the server can do it alone. */
export async function sendMap(kind, params) {
  if (kind !== 'lifeline' && kind !== 'risk') return
  const signal = AbortSignal.timeout(80000)
  try {
    const { queries } = await osm.queries(kind, params, signal)
    await Promise.allSettled(queries.map(async ({ key, query }) => {
      const body = await gzip(await ask(query, signal))
      if (body.size <= MAX_GZIP) await osm.upload(key, body, signal)
    }))
  } catch { /* the server downloads it */ }
}
