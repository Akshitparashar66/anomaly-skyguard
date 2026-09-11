import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import Reports from './Reports'
import { api } from '../lib/api'
import type { AlertRow } from '../lib/types'

const alert: AlertRow = {
  alert_id: 7, station_id: 'CCU', station_name: 'Kolkata',
  timestamp: '2024-12-02T09:00:00', severity: 'Critical', alert_type: 'Drift',
  parameter: 'temp', observed_value: 18.6, expected_range: '15.0-19.0C',
  change: '-4.2C', anomaly_score: 0.925, likely_cause: 'SENSOR MALFUNCTION',
  confidence: 57.5, evidence: ['temporal deviation scores 1.00'],
  recommended_action: 'Dispatch a field technician.', acknowledged: false,
  status: 'open', training_signal: null,
}

beforeEach(() => {
  vi.restoreAllMocks()
  vi.spyOn(api, 'alerts').mockResolvedValue([alert])
})

describe('Reports', () => {
  it('renders one row per alert with its shape and verdict', async () => {
    render(<Reports />)
    expect(await screen.findByText('Kolkata')).toBeInTheDocument()
    expect(screen.getByText('Drift')).toBeInTheDocument()
    expect(screen.getByText(/sensor malfunction/i)).toBeInTheDocument()
  })

  it('fetches the override vocabulary from the server rather than hardcoding it', async () => {
    const spy = vi.spyOn(api, 'overrideOptions').mockResolvedValue({
      alert_id: 7, kind: 'fault', alert_type: 'Drift',
      reasons: ['Confirmed sensor fault', 'Known issue – already ticketed',
                'Incorrect severity'],
    })
    render(<Reports />)
    await userEvent.click(await screen.findByRole('button', { name: /override/i }))
    await waitFor(() => expect(spy).toHaveBeenCalledWith(7))
    expect(await screen.findByText('Confirmed sensor fault')).toBeInTheDocument()
    // The event-shaped reason must NOT appear for a Drift alert.
    expect(screen.queryByText(/genuine event/i)).not.toBeInTheDocument()
  })

  it('acknowledges an alert through the API', async () => {
    const spy = vi.spyOn(api, 'acknowledge')
      .mockResolvedValue({ ...alert, acknowledged: true, status: 'acknowledged' })
    render(<Reports />)
    await userEvent.click(await screen.findByRole('button', { name: /acknowledge/i }))
    await waitFor(() => expect(spy).toHaveBeenCalledWith(7))
  })

  it('offers no triage controls on an alert already overridden', async () => {
    vi.spyOn(api, 'alerts').mockResolvedValue(
      [{ ...alert, status: 'overridden', training_signal: 'Confirmed sensor fault' }])
    render(<Reports />)
    expect(await screen.findByText('closed')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /acknowledge/i })).not.toBeInTheDocument()
  })
})
