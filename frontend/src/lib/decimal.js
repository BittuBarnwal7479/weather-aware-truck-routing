// Exact comparison of plain decimal strings such as "0.5000009999980000039999920000".
// The API sends full-precision values as strings (docs/API.md); converting them
// to JS numbers would round them, so they are compared digit by digit with BigInt.

const PLAIN_DECIMAL = /^(-?)(\d+)(?:\.(\d+))?$/

function parse(value) {
  const match = PLAIN_DECIMAL.exec(String(value))
  if (!match) throw new TypeError(`Not a plain decimal string: ${value}`)
  const [, sign, intPart, fracPart = ''] = match
  return { negative: sign === '-', intPart, fracPart }
}

// Returns -1, 0 or 1.
export function compareDecimal(a, b) {
  const x = parse(a)
  const y = parse(b)
  const scale = Math.max(x.fracPart.length, y.fracPart.length)
  const toBig = ({ negative, intPart, fracPart }) => {
    const digits = BigInt(intPart + fracPart.padEnd(scale, '0'))
    return negative ? -digits : digits
  }
  const bx = toBig(x)
  const by = toBig(y)
  return bx < by ? -1 : bx > by ? 1 : 0
}
