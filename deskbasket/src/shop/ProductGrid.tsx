import { Card } from '../components/ui/card'
import { Skeleton } from '../components/ui/skeleton'

const GRID = 'grid grid-cols-2 gap-3 sm:grid-cols-3 sm:gap-4 lg:grid-cols-4'

// Ten products are about to appear, in the places they will take
export function ProductGridLoading() {
  return (
    <>
      <p role="status" className="sr-only">
        Loading products…
      </p>
      <div className={GRID}>
        {Array.from({ length: 10 }, (_, place) => (
          <Card key={place}>
            <Skeleton className="aspect-square" />
            <Skeleton className="h-[20px] w-4/5" />
            <div className="flex items-center justify-between">
              <Skeleton className="h-[24px] w-1/3" />
              <Skeleton className="h-[36px] w-[72px]" />
            </div>
          </Card>
        ))}
      </div>
    </>
  )
}
