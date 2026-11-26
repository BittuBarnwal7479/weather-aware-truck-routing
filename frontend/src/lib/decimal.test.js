import { describe, expect, it } from 'vitest'

import { compareDecimal } from './decimal.js'

describe('compareDecimal', () => {
  it('compares beyond float precision', () => {
    // Equal as JS numbers, different as exact decimals.
    expect(0.5 === Number('0.50000000000000000001')).toBe(true)
    expect(compareDecimal('0.5', '0.50000000000000000001')).toBe(-1)
    expect(compareDecimal('0.5000009999980000039999920000', '0.5')).toBe(1)
  })

  it('treats trailing zeros as equal', () => {
    expect(compareDecimal('100', '100.000')).toBe(0)
    expect(compareDecimal('0', '0.0')).toBe(0)
  })

  it('handles integers, different lengths and negatives', () => {
    expect(compareDecimal('7000', '7200')).toBe(-1)
    expect(compareDecimal('10.5', '9.99999')).toBe(1)
    expect(compareDecimal('-1.5', '1')).toBe(-1)
  })

  it('rejects exponent notation and non-numbers', () => {
    expect(() => compareDecimal('1E+2', '1')).toThrow(TypeError)
    expect(() => compareDecimal('abc', '1')).toThrow(TypeError)
    expect(() => compareDecimal(0.5, '1')).not.toThrow()
  })
})
