import { cn } from '../lib/cn'
import { useMotion } from '../lib/gsap'
import { hasMouse } from '../lib/motion'
import { ProductArt } from '../shop/pictures/ProductPicture'

// Where each piece lies on the desk, how large it is, and how far it follows the mouse: what is higher moves more
const PIECES = [
  { sku: 'SKU-4', x: 268, y: 92, size: 1.75, reach: 14 },
  { sku: 'SKU-1', x: 262, y: 322, size: 1.95, reach: 20 },
  { sku: 'SKU-2', x: 474, y: 322, size: 0.98, reach: 28 },
  { sku: 'SKU-5', x: 588, y: 128, size: 1.5, reach: 34 },
  { sku: 'SKU-8', x: 622, y: 330, size: 0.74, reach: 24 },
]
const TURNED = 'rotate(-12 400 240)'

let landed = false // the pieces are put on the desk once, not every time somebody comes back to the page

// A tidy desk seen from above, laid out from the shop's own products. Only a picture: the page says the same in words
export function Desk({ className }: { className?: string }) {
  const ref = useMotion<SVGSVGElement>((desk, gsap, gone) => {
    const pieces = [...desk.querySelectorAll<SVGGElement>('[data-reach]')]
    if (!landed) {
      gsap.from(pieces, {
        opacity: 0,
        scale: 1.14,
        transformOrigin: '50% 50%',
        duration: 0.45,
        ease: 'power3.out',
        stagger: 0.07,
        onComplete: () => {
          landed = true
        },
      })
    }
    const area = desk.parentElement // the whole band, also where the words are
    if (area === null || !hasMouse()) return
    const follow = pieces.map((piece) => {
      const how = { duration: 0.7, ease: 'power3.out' }
      return { reach: Number(piece.dataset.reach), x: gsap.quickTo(piece, 'x', how), y: gsap.quickTo(piece, 'y', how) }
    })
    const lean = (across: number, down: number): void => {
      for (const { reach, x, y } of follow) {
        x(across * reach)
        y(down * reach)
      }
    }
    area.addEventListener(
      'pointermove',
      ({ clientX, clientY }) => {
        const { left, top, width, height } = area.getBoundingClientRect()
        lean((clientX - left) / width - 0.5, (clientY - top) / height - 0.5)
      },
      { signal: gone },
    )
    area.addEventListener('pointerleave', () => { lean(0, 0) }, { signal: gone })
  }, 'desk')

  return (
    <svg ref={ref} viewBox="0 0 800 480" aria-hidden="true" className={cn('overflow-visible', className)}>
      <g data-reach="8" className="flat-shadow">
        <g transform={TURNED}>
          <rect x="60" y="184" width="700" height="310" rx="20" className="fill-white" />
          <rect x="76" y="200" width="668" height="278" rx="10" className="fill-none stroke-lagoon" strokeWidth="3" strokeDasharray="13 9" />
        </g>
      </g>
      {PIECES.map(({ sku, x, y, size, reach }) => (
        <g key={sku} data-reach={reach} className="flat-shadow">
          <g transform={`${TURNED} translate(${String(x - 80 * size)} ${String(y - 80 * size)}) scale(${String(size)})`}>
            <ProductArt sku={sku} />
          </g>
        </g>
      ))}
    </svg>
  )
}
