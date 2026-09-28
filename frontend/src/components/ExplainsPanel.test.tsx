import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import ExplainsPanel from './ExplainsPanel'
import type { AlertRow, StationLive } from '../lib/types'

const s = (over: Partial<StationLive> = {}): StationLive => ({
  station_id: 'CCU', name: 'Kolkata', lat: 22.5, lng: 88.3,
  severity: 'Critical', final_score: 0.92, confidence: 57.5,
  likely_cause: 'SENSOR MALFUNCTION', parameter: 'temp',
  temporal_score: 1.0, spatial_score: 0.5, cross_sensor_score: 1.0,
  evidence: ['temporal deviation scores 1.00', 'no cluster neighbours'],
  reading: { temp: 42.1 }, ...over,
})

describe('ExplainsPanel', () => {
  it('shows every channel score, since the verdict rests on their pattern', () => {
    render(<ExplainsPanel station={s({ station_id: 'DEL', spatial_score: 0.33 })} />)
    expect(screen.getByText('Temporal deviation')).toBeInTheDocument()
    expect(screen.getByText('Spatial deviation')).toBeInTheDocument()
    expect(screen.getByText('Cross-sensor inconsistency')).toBeInTheDocument()
    expect(screen.getAllByText('1.00')).toHaveLength(2)
    expect(screen.getByText('0.33')).toBeInTheDocument()
  })

  it('renders the verdict in readable case with its score', () => {
    render(<ExplainsPanel station={s()} />)
    expect(screen.getByText('Sensor malfunction')).toBeInTheDocument()
    expect(screen.getByText('Anomaly score: 0.92')).toBeInTheDocument()
  })

  it('summarises the evidence as reasoning on the compact card', () => {
    render(<ExplainsPanel station={s()} />)
    expect(screen.getByText(/Temporal deviation scores 1\.00\. No cluster neighbours\./)).toBeInTheDocument()
  })

  it('lists every evidence line in the full analysis', () => {
    render(<ExplainsPanel station={s()} full />)
    expect(screen.getByText('temporal deviation scores 1.00')).toBeInTheDocument()
    expect(screen.getByText('no cluster neighbours')).toBeInTheDocument()
  })

  it('labels confidence as boundary distance, not certainty', () => {
    // Guards against the misreading that a 57.5% Critical is "unreliable".
    render(<ExplainsPanel station={s()} full />)
    expect(screen.getByText(/boundary confidence/i)).toBeInTheDocument()
  })

  it('shows the recommended action when the station has a live alert', () => {
    const alert = { recommended_action: 'Dispatch a field technician.' } as AlertRow
    render(<ExplainsPanel station={s()} alert={alert} full />)
    expect(screen.getByText('Dispatch a field technician.')).toBeInTheDocument()
  })

  it('flags that spatial carries nothing for an isolated station', () => {
    render(<ExplainsPanel station={s({ station_id: 'CCU', spatial_score: 0.5 })} />)
    expect(screen.getByText(/no neighbours/i)).toBeInTheDocument()
    expect(screen.queryByText('0.50')).not.toBeInTheDocument()
  })

  it('does not claim neutrality for a clustered station', () => {
    render(<ExplainsPanel station={s({ station_id: 'DEL', spatial_score: 0.9 })} />)
    expect(screen.queryByText(/no neighbours/i)).not.toBeInTheDocument()
  })

  it('says a warming-up station has no verdict yet', () => {
    render(<ExplainsPanel station={s({ warming_up: true })} />)
    expect(screen.getByText('Warming up')).toBeInTheDocument()
    expect(screen.queryByText('Sensor malfunction')).not.toBeInTheDocument()
  })

  it('opens the full analysis from the compact card', async () => {
    const onViewFull = vi.fn()
    render(<ExplainsPanel station={s()} onViewFull={onViewFull} />)
    await userEvent.click(screen.getByRole('button', { name: /view full analysis/i }))
    expect(onViewFull).toHaveBeenCalled()
  })
})
