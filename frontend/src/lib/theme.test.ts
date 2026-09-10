import { describe, it, expect } from 'vitest'
import { severityColor, causeLabel, SEVERITY_ORDER } from './theme'

describe('severityColor', () => {
  it('maps every band to a distinct dot colour', () => {
    const dots = SEVERITY_ORDER.map((s) => severityColor(s).dot)
    expect(new Set(dots).size).toBe(4)
  })

  it('uses muted green for Normal and muted red for Critical', () => {
    expect(severityColor('Normal').dot).toContain('healthy')
    expect(severityColor('Critical').dot).toContain('danger-700')
  })

  it('falls back to Normal styling for an unknown band', () => {
    expect(severityColor('Nonsense' as never)).toEqual(severityColor('Normal'))
  })
})

describe('causeLabel', () => {
  it('title-cases the shouty backend verdicts', () => {
    expect(causeLabel('SENSOR MALFUNCTION')).toBe('Sensor malfunction')
    expect(causeLabel('POTENTIAL GENUINE METEOROLOGICAL EVENT'))
      .toBe('Potential genuine meteorological event')
  })

  it('keeps the dash-separated verdicts readable', () => {
    expect(causeLabel('UNCERTAIN - OPERATOR REVIEW')).toBe('Uncertain - operator review')
  })
})
