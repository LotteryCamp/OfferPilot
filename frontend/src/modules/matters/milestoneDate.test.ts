import { describe, expect, it } from 'vitest'
import { milestoneDate } from './milestoneDate'

describe('milestoneDate', () => {
  it('preserves date-only values', () => {
    expect(milestoneDate('2027-09-12')).toBe('2027-09-12')
  })

  it('converts UTC deadlines across the Beijing date boundary', () => {
    expect(milestoneDate('2027-09-11T18:00:00Z')).toBe('2027-09-12')
    expect(milestoneDate('2027-12-31T18:00:00Z')).toBe('2028-01-01')
  })

  it('converts timestamps with an explicit offset', () => {
    expect(milestoneDate('2027-09-12T01:00:00+08:00')).toBe('2027-09-12')
    expect(milestoneDate('2027-09-12T22:00:00-04:00')).toBe('2027-09-13')
  })

  it('omits missing and invalid dates', () => {
    for (const value of [null, '', '2027-02-30', '2027-09-12T22:00:00', 'invalid']) {
      expect(milestoneDate(value)).toBeNull()
    }
  })
})
