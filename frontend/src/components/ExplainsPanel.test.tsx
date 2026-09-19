import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import ExplainsPanel from './ExplainsPanel'
import type { StationLive } from '../lib/types'

const s = (over: Partial<StationLive> = {}): StationLive => ({
  station_id: 'CCU', name: 'Kolkata', lat: 22.5, lng: 88.3,
  severity: 'Critical', final_score: 0.92, confidence: 57.5,
  likely_cause: 'SENSOR MALFUNCTION', parameter: 'temp',
  temporal_score: 1.0, spatial_score: 0.5, cross_sensor_score: 1.0,
  evidence: ['temporal deviation scores 1.00', 'no cluster neighbours'],
  reading: { temp: 42.1 }, ...over,
})

describe('ExplainsPanel', () => {
  it('shows all three channel scores, since the verdict rests on their pattern', () => {
    render(<ExplainsPanel station={s()} />)
    // Match the bar labels exactly -- the evidence list also mentions these
    // words, so a loose regex would pass without the bars existing at all.
    expect(screen.getByText('Temporal (own history)')).toBeInTheDocument()
    expect(screen.getByText('Spatial (vs neighbours)')).toBeInTheDocument()
    expect(screen.getByText('Cross-sensor (physical consistency)')).toBeInTheDocument()
    // temporal and cross-sensor are both 1.0 in this fixture; spatial is 0.5.
    expect(screen.getAllByText('100%')).toHaveLength(2)
    expect(screen.getByText('50%')).toBeInTheDocument()
  })

  it('closes with a single verdict line naming the cause and the confidence', () => {
    render(<ExplainsPanel station={s()} />)
    expect(screen.getByText(/Verdict: Sensor malfunction at 58% confidence/))
      .toBeInTheDocument()
  })

  it('renders the verdict in readable case', () => {
    render(<ExplainsPanel station={s()} />)
    expect(screen.getByText('Sensor malfunction')).toBeInTheDocument()
  })

  it('lists every evidence line the backend supplied', () => {
    render(<ExplainsPanel station={s()} />)
    expect(screen.getByText(/no cluster neighbours/)).toBeInTheDocument()
  })

  it('labels confidence as boundary distance, not certainty', () => {
    // Guards against the misreading that a 57.5% Critical is "unreliable".
    render(<ExplainsPanel station={s()} />)
    expect(screen.getByText(/boundary confidence/i)).toBeInTheDocument()
  })

  it('flags that spatial is neutral for an isolated station', () => {
    render(<ExplainsPanel station={s({ station_id: 'CCU', spatial_score: 0.5 })} />)
    expect(screen.getByText(/no neighbours/i)).toBeInTheDocument()
  })

  it('does not claim neutrality for a clustered station', () => {
    render(<ExplainsPanel station={s({ station_id: 'DEL', spatial_score: 0.9 })} />)
    expect(screen.queryByText(/no neighbours/i)).not.toBeInTheDocument()
  })
})
