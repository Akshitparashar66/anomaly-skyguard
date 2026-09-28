import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import StationDetail from './StationDetail'
import { api } from '../lib/api'
import type { ReadingRow } from '../lib/types'

const reading: ReadingRow = {
  reading_id: 1, timestamp: '2024-09-04T16:00:00+00:00',
  temp: 25.4, humidity: 90, pressure: 955.8, rainfall: 0, final_score: 0.12, severity: 'Normal',
}

async function openTelemetry() {
  render(<StationDetail stationId="JAI" station={undefined} prev={undefined} row={undefined}
    alerts={[]} feedTime={null} connected onSelect={() => {}} />)
  await userEvent.click(screen.getByRole('tab', { name: 'Telemetry' }))
}

beforeEach(() => { vi.restoreAllMocks() })

describe('StationDetail telemetry', () => {
  it('says it is loading while the first request is in flight, not that there is no data', async () => {
    vi.spyOn(api, 'readings').mockReturnValue(new Promise(() => {}))
    await openTelemetry()
    expect(screen.getByText(/loading readings/i)).toBeInTheDocument()
    expect(screen.queryByText(/no readings recorded/i)).not.toBeInTheDocument()
  })

  it('reports an unreachable backend instead of an empty station', async () => {
    vi.spyOn(api, 'readings').mockRejectedValue(new Error('502'))
    await openTelemetry()
    expect(await screen.findByText(/couldn't reach the backend/i)).toBeInTheDocument()
  })

  it('says there is no data only when the backend answered with none', async () => {
    vi.spyOn(api, 'readings').mockResolvedValue([])
    await openTelemetry()
    expect(await screen.findByText(/no readings recorded yet/i)).toBeInTheDocument()
  })

  it('lists the readings once they arrive', async () => {
    vi.spyOn(api, 'readings').mockResolvedValue([reading])
    await openTelemetry()
    expect(await screen.findByText('955.8')).toBeInTheDocument()
    expect(screen.getByText(/1 readings, newest first/)).toBeInTheDocument()
  })
})
