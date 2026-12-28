import { RotateCcw, RotateCw } from 'lucide-react'
import { useState, type KeyboardEvent, type PointerEvent } from 'react'
import { Button } from '../../components/ui/button'
import { cn } from '../../lib/cn'
import { PICTURES, UNKNOWN } from './pictures'

const FURTHEST = 35 // degrees, to either side
const STEP = 10
const FLAT = [0]
const THICK = [-10, -8, -6, -4, -2, 0] // a thick layer is drawn again behind itself: from the side it looks solid

const wantsLessMotion = (): boolean => window.matchMedia('(prefers-reduced-motion: reduce)').matches

// A product's picture that turns: by dragging, with the two buttons, or with the arrow keys. For a screen reader it is a
// slider, which is the element people already know how to move left and right.
export function PictureTurner({ sku, name }: { sku: string; name: string }) {
  const [angle, setAngle] = useState(0)
  const [dragged, setDragged] = useState(false)
  const [grip, setGrip] = useState<{ x: number; angle: number } | null>(null) // where a finger or the mouse took hold
  const turnTo = (next: number): void => {
    setAngle(Math.round(Math.max(-FURTHEST, Math.min(FURTHEST, next))))
  }

  const onKeyDown = (event: KeyboardEvent): void => {
    const next = { ArrowLeft: angle - STEP, ArrowRight: angle + STEP, Home: -FURTHEST, End: FURTHEST }[event.key]
    if (next === undefined) return
    event.preventDefault() // otherwise Home and End would scroll the page
    turnTo(next)
  }
  const onPointerDown = (event: PointerEvent<HTMLDivElement>): void => {
    if (wantsLessMotion()) return // the buttons and keys still work: they change the picture at once, without a movement
    event.currentTarget.setPointerCapture(event.pointerId)
    setGrip({ x: event.clientX, angle })
    setDragged(true)
  }
  const onPointerMove = (event: PointerEvent<HTMLDivElement>): void => {
    if (grip !== null) turnTo(grip.angle + (event.clientX - grip.x) / 4)
  }
  const letGo = (): void => {
    setGrip(null)
  }

  const side = angle === 0 ? 'Seen from the front' : `Turned ${String(Math.abs(angle))} degrees to the ${angle < 0 ? 'left' : 'right'}`
  return (
    <div>
      <div
        role="slider"
        tabIndex={0}
        aria-label={`Turn the picture of ${name}`}
        aria-valuemin={-FURTHEST}
        aria-valuemax={FURTHEST}
        aria-valuenow={angle}
        aria-valuetext={side}
        onKeyDown={onKeyDown}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={letGo}
        onPointerCancel={letGo}
        className="relative aspect-[4/3] cursor-grab touch-pan-y rounded-card bg-mist-tint select-none perspective-[900px] active:cursor-grabbing sm:aspect-[6/5]"
      >
        <div
          className={cn('absolute inset-0 transform-3d', grip === null && 'transition-transform duration-200')}
          style={{ transform: `rotateY(${String(angle)}deg)` }}
        >
          {(PICTURES[sku] ?? UNKNOWN).flatMap(({ depth, thick = false, art }, layer) =>
            (thick ? THICK : FLAT).map((behind) => (
              <svg
                key={`${String(layer)}${String(behind)}`}
                viewBox="0 0 160 160"
                aria-hidden="true"
                className="absolute inset-0 size-full"
                style={{ transform: `translateZ(${String((depth + behind) * 2.5)}px)` }}
              >
                {art}
              </svg>
            )),
          )}
        </div>
        {!dragged && <p className="pointer-events-none absolute right-3 bottom-2 text-note text-muted motion-reduce:hidden">Drag to turn</p>}
      </div>
      <div className="mt-3 flex justify-center gap-2">
        <Button variant="secondary" size="small" onClick={() => { turnTo(angle - STEP) }}>
          <RotateCcw aria-hidden="true" /> Rotate left
        </Button>
        <Button variant="secondary" size="small" onClick={() => { turnTo(angle + STEP) }}>
          Rotate right <RotateCw aria-hidden="true" />
        </Button>
      </div>
    </div>
  )
}
