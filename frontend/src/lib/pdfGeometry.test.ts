import { toCssRect } from './pdfGeometry'

describe('toCssRect', () => {
  it('scales PDF points to rendered pixels without flipping the y axis', () => {
    expect(toCssRect({ x0: 72, y0: 100, x1: 144, y1: 112 }, { width_pt: 612 }, 1224)).toEqual({
      left: 144,
      top: 200,
      width: 144,
      height: 24,
    })
  })
})
