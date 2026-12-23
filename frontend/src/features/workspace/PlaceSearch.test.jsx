import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, test, vi } from 'vitest'
import { places } from '../../api/endpoints'
import PlaceSearch from './PlaceSearch'

vi.mock('../../api/endpoints', () => ({ places: { search: vi.fn(), lookup: vi.fn() } }))
const found = { name: 'Kolhapur District', display_name: 'Kolhapur District, India', kind: 'district', lat: 16.5, lon: 74.2, bbox: [73, 15, 75, 17], osm_type: 'relation', osm_id: 9, boundary: null, area_km2: null }

beforeEach(() => { vi.clearAllMocks(); places.search.mockResolvedValue({ items: [found] }) })
async function choose(onPick) {
  render(<PlaceSearch onPick={onPick} />)
  await userEvent.type(screen.getByRole('combobox'), 'kolhapur')
  await userEvent.click(await screen.findByRole('option'))
}

test('choosing a result adds its real outline', async () => {
  const boundary = { type: 'Polygon', coordinates: [] }
  places.lookup.mockResolvedValue({ place: { name: 'Kolhapur', bbox: [73.1, 15.1, 74.9, 16.9], boundary, area_km2: 7686.5 } })
  const onPick = vi.fn()
  await choose(onPick)
  await waitFor(() => expect(onPick).toHaveBeenCalledWith({ ...found, bbox: [73.1, 15.1, 74.9, 16.9], boundary, area_km2: 7686.5 }))
  expect(screen.queryByRole('status')).toBeNull()
})

test('a missing outline still selects the place and says the box is used', async () => {
  places.lookup.mockRejectedValue(new Error('503'))
  const onPick = vi.fn()
  await choose(onPick)
  await waitFor(() => expect(onPick).toHaveBeenCalledWith(found))
  expect(await screen.findByText(/whole box around this place/)).toBeInTheDocument()
})
