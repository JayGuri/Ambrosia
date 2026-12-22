import { describe, expect, it } from 'vitest'
import { runLines, sources, toCsv } from './runInfo'

describe('toCsv', () => {
  it('quotes separators and defuses formula-looking text but not numbers', () => {
    expect(toCsv([['a,b', 'say "hi"', '=HYPERLINK("x")', -3, null]])).toBe('"a,b","say ""hi""","\'=HYPERLINK(""x"")",-3,')
  })
})

describe('runLines and sources', () => {
  const det = { kind: 'detection', created_at: '2026-12-22T10:00:00Z', params: { pre: { start: '2022-06-01', end: '2022-06-30' }, post: { start: '2022-08-25', end: '2022-09-20' } }, result: { stats: { scenes_pre: 4, scenes_post: 5, orbit: 'descending', threshold_db: -3, threshold_method: 'otsu', resolution_m: 20 } } }
  it('states both detection periods and the Copernicus attribution with years', () => {
    const rows = Object.fromEntries(runLines(det))
    expect(rows['Reference period']).toBe('Wed 1 Jun 2022 to Thu 30 Jun 2022')
    expect(rows['Radar passes']).toContain('4 in the reference period, 5 in the period checked')
    expect(sources(det)[0]).toMatch(/^Contains modified Copernicus Sentinel data 2022 /)
  })
  it('marks a circle lifeline as a scenario', () => {
    const a = { kind: 'lifeline', created_at: '2026-12-22T10:00:00Z', params: { flood: { source: 'circle', radius_m: 1100, lat: 19.08, lon: 73 }, facility_types: ['hospital'] }, result: {} }
    expect(Object.fromEntries(runLines(a))['Flood area']).toMatch(/^Scenario: a 1\.1 km circle/)
  })
})
