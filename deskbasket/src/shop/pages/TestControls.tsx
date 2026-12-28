import { Button } from '../../components/ui/button'
import { AskFirst } from '../../components/ui/dialog'
import { useFault } from '../../data/bridge'
import { forgetMyOrders } from '../../data/myOrders'
import { clearFault } from '../../data/pretend/badRelease'
import { setNextResult, useNextResult } from '../../data/pretend/controls'
import type { NextResult } from '../../data/pretend/engine'
import { showClock } from '../../lib/time'

const RESULTS: Record<NextResult, string> = {
  normal: 'Normal',
  'out-of-stock': 'Out of stock',
  'unknown-product': 'Unknown product',
  'payment-fails': 'Payment fails',
  timeout: 'Timeout',
  'server-error': 'Server error',
}

// Not in any menu, and only in the demo's files: lets a tester see every way an order can go
export function TestControls() {
  const next = useNextResult()
  const fault = useFault()
  return (
    <section className="max-w-[560px]">
      <h1 className="text-title lg:text-title-wide">For testing only</h1>
      <p className="mt-3 text-muted">What you choose here happens to the next order. The one after it is a normal one again.</p>
      <label htmlFor="next-result" className="mt-6 block font-bold">
        Next order result
      </label>
      <select
        id="next-result"
        value={next}
        onChange={({ target }) => { setNextResult(target.value as NextResult) }}
        className="mt-2 h-[44px] w-full rounded-control border border-edge bg-white px-3"
      >
        {Object.entries(RESULTS).map(([value, label]) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </select>
      <h2 className="mt-8 text-body tracking-normal">The bad release</h2>
      <p className="mt-1 text-muted">
        {fault === null ? 'Not out. OpsPilot starts it with its replay.' : `Out since ${showClock(fault.startedAt)}: 3 of 10 orders fail.`}
      </p>
      <div className="mt-3 flex flex-wrap gap-3">
        <Button variant="secondary" size="small" disabled={fault === null} onClick={clearFault}>
          Clear fault state
        </Button>
        <AskFirst button="Reset all demo data" question="Clear all pretend orders and carts on this device?" yes="Reset all demo data" onYes={forgetMyOrders} />
      </div>
    </section>
  )
}
