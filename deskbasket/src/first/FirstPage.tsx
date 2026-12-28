import { ModeLine } from '../components/ModeLine'
import { Button } from '../components/ui/button'

// The first page of the site: what the two apps are and where they start. OpsPilot's half comes with the replay.
export function FirstPage() {
  return (
    <div className="flex min-h-dvh flex-col">
      <main className="mx-auto w-full max-w-[1168px] flex-1 px-4 py-12 sm:px-6">
        <h1 className="max-w-[12ch] text-hero">DeskBasket + OpsPilot</h1>
        <p className="mt-6 max-w-[34ch] text-heading leading-[1.4]">
          Customers order here. Something breaks. OpsPilot finds the cause. Ordering works again.
        </p>
        <Button asChild className="mt-8">
          <a href="shop/" target="_blank" rel="noopener">
            Open the shop
          </a>
        </Button>
      </main>
      <div className="sticky bottom-0">
        <ModeLine />
      </div>
    </div>
  )
}
