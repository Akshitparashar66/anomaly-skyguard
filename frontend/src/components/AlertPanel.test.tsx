import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import AlertPanel from './AlertPanel'
import type { AlertRow } from '../lib/types'

const a = (over: Partial<AlertRow>): AlertRow => ({
  alert_id: 1, station_id: 'DEL', station_name: 'Delhi',
  timestamp: '2024-01-01T00:00:00', severity: 'Suspicious', alert_type: 'Spike',
  parameter: 'temp', observed_value: 30, expected_range: '20-24C', change: '+8C',
  anomaly_score: 0.5, likely_cause: 'SENSOR MALFUNCTION', confidence: 60,
  evidence: [], recommended_action: null, acknowledged: false,
  status: 'open', training_signal: null, ...over,
})

describe('AlertPanel', () => {
  it('renders an empty state rather than a blank box', () => {
    render(<AlertPanel alerts={[]} selected={null} onSelect={() => {}} />)
    expect(screen.getByText(/no open alerts/i)).toBeInTheDocument()
  })

  it('orders by priority, not by recency', () => {
    const alerts = [
      a({ alert_id: 1, station_name: 'Delhi', severity: 'Suspicious', confidence: 95 }),
      a({ alert_id: 2, station_name: 'Kolkata', severity: 'Critical', confidence: 57 }),
    ]
    render(<AlertPanel alerts={alerts} selected={null} onSelect={() => {}} />)
    const rows = screen.getAllByRole('button')
    expect(rows[0]).toHaveTextContent('Kolkata')
  })

  it('calls onSelect with the station id when a row is clicked', async () => {
    const onSelect = vi.fn()
    render(<AlertPanel alerts={[a({ station_id: 'CCU' })]}
                       selected={null} onSelect={onSelect} />)
    await userEvent.click(screen.getAllByRole('button')[0])
    expect(onSelect).toHaveBeenCalledWith('CCU')
  })

  it('shows the anomaly shape so the operator can tell a drift from a spike', () => {
    render(<AlertPanel alerts={[a({ alert_type: 'Drift' })]}
                       selected={null} onSelect={() => {}} />)
    expect(screen.getByText('Drift')).toBeInTheDocument()
  })

  it('keeps an acknowledged alert listed, since it can still be overridden', () => {
    render(<AlertPanel alerts={[a({ status: 'acknowledged', acknowledged: true })]}
                       selected={null} onSelect={() => {}} />)
    expect(screen.getByRole('button', { name: /^acknowledged$/i })).toBeDisabled()
    expect(screen.getByRole('button', { name: /override/i })).toBeEnabled()
  })

  it('hides alerts that are no longer open', () => {
    render(<AlertPanel alerts={[a({ status: 'overridden' })]}
                       selected={null} onSelect={() => {}} />)
    expect(screen.getByText(/no open alerts/i)).toBeInTheDocument()
  })
})
