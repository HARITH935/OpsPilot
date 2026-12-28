import { useReveal } from '../lib/gsap'
import { ProductPicture } from '../shop/pictures/ProductPicture'

const STEPS = ['Open the shop and place an order.', 'Open OpsPilot and start the replay.', 'Place another order and watch it fail, then recover.']

// The three steps, on a desk mat. The things beside it drift a little while the page scrolls past: the only place that does
export function HowItWorks() {
  const steps = useReveal<HTMLOListElement>()
  return (
    <section aria-labelledby="how" className="overflow-hidden bg-mist-blue px-4 py-12 sm:px-6">
      <div className="relative mx-auto max-w-[1120px]">
        <div className="flat-shadow rounded-card bg-white p-2 sm:p-3">
          <div className="rounded-control border-2 border-dashed border-lagoon px-4 py-6 sm:px-8 sm:py-8">
            <h2 id="how" className="max-w-[60%] text-title">
              How this demo works
            </h2>
            <ol ref={steps} className="mt-6 grid gap-6 md:grid-cols-3 md:gap-12">
              {STEPS.map((step, index) => (
                <li key={step} className="flex items-center gap-4 md:block">
                  <span className="block min-w-[32px] text-hero leading-none font-extrabold tracking-[-0.03em] text-deep-teal">{index + 1}</span>
                  <span className="block font-bold text-balance md:mt-3">{step}</span>
                </li>
              ))}
            </ol>
          </div>
        </div>
        <ProductPicture sku="SKU-5" className="drift flat-shadow absolute -top-[72px] right-[3%] w-[150px] rotate-12 sm:w-[210px]" />
        <ProductPicture sku="SKU-2" className="drift flat-shadow absolute -bottom-[56px] left-[62%] w-[110px] -rotate-[24deg] max-md:hidden" />
      </div>
    </section>
  )
}
