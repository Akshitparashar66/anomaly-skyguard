import { describe, it, expect } from 'vitest'
import { feedAgo, formatFeedTime, parseTs } from './stations'

describe('parseTs', () => {
  it('reads a naive socket timestamp as UTC, like the REST one', () => {
    // The tick carries the replay clock without an offset; alerts carry +00:00.
    expect(parseTs('2024-09-25T07:00:00')).toBe(parseTs('2024-09-25T07:00:00+00:00'))
    expect(parseTs('2024-09-25T07:00:00Z')).toBe(Date.UTC(2024, 8, 25, 7))
  })
})

describe('formatFeedTime', () => {
  it('shows feed time in IST with a three-letter month', () => {
    expect(formatFeedTime('2024-09-25T07:00:00')).toBe('25 Sep, 12:30 IST')
    expect(formatFeedTime('2024-09-25T07:00:00+00:00', true)).toBe('25 Sep 2024, 12:30 IST')
  })
})

describe('feedAgo', () => {
  it('measures age in feed time across the two timestamp formats', () => {
    expect(feedAgo('2024-09-04T16:00:00+00:00', '2024-09-04T22:00:00')).toBe('6 h ago')
  })

  it('declines to guess once the replay has looped behind the alert', () => {
    expect(feedAgo('2024-09-20T16:00:00+00:00', '2024-09-01T02:00:00')).toBeNull()
  })
})
