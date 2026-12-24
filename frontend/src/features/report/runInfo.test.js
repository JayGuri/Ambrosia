import { describe, expect, it } from 'vitest'
import { mapStyle, periodLine, reopenNames, reopenNote, reopenRoads, runLines, sources, toCsv } from './runInfo'
import { day, ordinal } from '../../lib/format'
import { frame } from './ReportMap'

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
  it('puts both periods on one header line, only for detections', () => {
    expect(periodLine(det)).toBe('Reference 1 Jun to 30 Jun 2022 · Checked 25 Aug to 20 Sep 2022')
    expect(periodLine({ ...det, params: { pre: { start: '2021-12-20', end: '2022-01-10' }, post: det.params.post } })).toContain('20 Dec 2021 to 10 Jan 2022')
    expect(periodLine({ kind: 'risk', params: {} })).toBe(null)
  })
  it('writes September and ordinals consistently', () => {
    expect(day('2022-09-10')).toBe('Sat 10 Sep 2022')
    expect([1, 2, 3, 4, 11, 12, 13, 21, 91.4, 100, 0].map(ordinal)).toEqual(['1st', '2nd', '3rd', '4th', '11th', '12th', '13th', '21st', '91st', '100th', '0th'])
  })
  it('colours map features by what they mean and leaves unknown layers out', () => {
    expect(mapStyle('lifeline', { layer: 'facility', status: 'cut_off', name: 'A' })).toMatchObject({ fill: '#f05258', label: 'A: cut off' })
    expect(mapStyle('lifeline', { layer: 'other' })).toBe(null)
  })
  it('says what to reopen, for whom, and why the list can be empty', () => {
    const s = { rank: 1, roads: ['Palm Beach Road', 'NH 48'], flooded_m: 1240, reconnects: ['A', 'B', 'C', 'D', 'E'].map((name) => ({ name })) }
    expect(reopenRoads(s)).toBe('1.2 km of Palm Beach Road, NH 48')
    expect(reopenRoads({ ...s, flooded_m: 340 })).toMatch(/^340 m of/)
    expect(reopenNames(s)).toBe('A, B, C, D and 1 more')
    expect(mapStyle('lifeline', { layer: 'reopen', rank: 2, name: 'NH 48' }).label).toBe('Reopen 2nd: NH 48')
    expect(reopenNote({ reopen: [], summary: { cut_off: 3 } })).toMatch(/stands in the water/)
    expect([reopenNote({ reopen: [], summary: { cut_off: 0 } }), reopenNote({ summary: { cut_off: 3 } }), reopenNote({ reopen: [s], summary: { cut_off: 5 } })]).toEqual([null, null, null])
  })
  it('marks a circle lifeline as a scenario', () => {
    const a = { kind: 'lifeline', created_at: '2026-12-22T10:00:00Z', params: { flood: { source: 'circle', radius_m: 1100, lat: 19.08, lon: 73 }, facility_types: ['hospital'] }, result: {} }
    expect(Object.fromEntries(runLines(a))['Flood area']).toMatch(/^Scenario: a 1\.1 km circle/)
  })
})

describe('report map', () => {
  it('fits the area in the frame, north up, with tiles covering all of it', () => {
    const b = [73.69, 15.74, 74.7, 17.18], v = frame(b)
    const [x0, y0] = v.project([b[0], b[3]]), [x1, y1] = v.project([b[2], b[1]])
    expect(x0).toBeGreaterThan(0); expect(y0).toBeGreaterThan(0); expect(x1).toBeLessThan(864); expect(y1).toBeLessThan(v.h)
    expect(Math.min(...v.tiles.map((t) => t.x))).toBeLessThanOrEqual(0)
    expect(Math.max(...v.tiles.map((t) => t.y + t.size))).toBeGreaterThanOrEqual(v.h)
    expect(v.tiles.length).toBeLessThan(40)
  })
})
