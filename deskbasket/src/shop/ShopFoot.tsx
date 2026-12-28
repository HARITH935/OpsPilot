import { startTour, useTour } from '../data/tour'
import { setRecruiter, useRecruiter } from '../data/recruiter'
import { Button } from '../components/ui/button'
import { cn } from '../lib/cn'

// The end of every page. What the switch turns on isn't named while it is off: until then this is a shop like any other
export function ShopFoot() {
  const on = useRecruiter()
  const touring = useTour() !== null
  return (
    <section aria-label="About this demo" className="border-t border-line">
      <div className="mx-auto flex max-w-[1168px] flex-wrap items-center gap-x-6 gap-y-3 px-4 py-4 text-small sm:px-6">
        <button type="button" role="switch" aria-checked={on} onClick={() => { setRecruiter(!on) }} className="flex min-h-[44px] cursor-pointer items-center gap-3 rounded-control text-left">
          <span aria-hidden="true" className={cn('flex h-[24px] w-[40px] shrink-0 items-center rounded-full border-2 px-[2px] transition-colors duration-150', on ? 'border-deep-teal bg-deep-teal' : 'border-edge bg-white')}>
            <span className={cn('size-[16px] rounded-full transition-transform duration-150', on ? 'translate-x-[16px] bg-white' : 'bg-edge')} />
          </span>
          <span>
            <span className="block font-bold">Recruiter mode</span>
            <span className="block text-muted">{on ? 'Shows what OpsPilot is told about your orders.' : 'Shows what goes on behind the shop.'}</span>
          </span>
        </button>
        {on && !touring && (
          <Button variant="secondary" size="small" onClick={startTour}>
            Take the tour
          </Button>
        )}
        <a href="../" className="rounded-control font-bold text-deep-teal underline underline-offset-4 sm:ml-auto">
          How this demo works
        </a>
      </div>
    </section>
  )
}
