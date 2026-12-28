import { Mark } from '../components/Mark'
import { ProductPicture } from '../shop/pictures/ProductPicture'

const ON_THE_SHELF = ['SKU-1', 'SKU-5', 'SKU-2', 'SKU-8']

// A small drawn picture of the shop. It has the shop's trouble too: then its banner is in the picture
export function ShopScreen({ trouble }: { trouble: boolean }) {
  return (
    <div aria-hidden="true" className="aspect-[16/9] overflow-hidden rounded-card border border-line bg-white shadow-2">
      <div className="flex h-[17%] items-center gap-3 bg-abyss px-4 text-white">
        <Mark className="h-[56%]" />
        <span className="h-[40%] flex-1 rounded-control bg-white" />
        <span className="h-[14%] w-[12%] rounded-full bg-mist-blue" />
        <span className="aspect-square h-[40%] rounded-full bg-lagoon" />
      </div>
      <div className={trouble ? 'flex h-[9%] items-center gap-2 bg-rust-tint px-4' : 'flex h-[9%] items-center gap-2 px-4'}>
        {trouble ? (
          <>
            <span className="aspect-square h-[36%] rounded-full bg-rust" />
            <span className="h-[20%] w-[52%] rounded-full bg-rust" />
          </>
        ) : (
          [16, 24, 20, 14].map((width, index) => <span key={width} style={{ width: `${String(width)}%` }} className={index === 0 ? 'h-[52%] rounded-full bg-deep-teal' : 'h-[52%] rounded-full bg-mist-blue'} />)
        )}
      </div>
      <div className="grid h-[74%] grid-cols-4 gap-3 px-4 pt-1">
        {ON_THE_SHELF.map((sku) => (
          <div key={sku} className="flex h-[92%] flex-col gap-2 rounded-control border border-line p-2">
            <div className="min-h-0 flex-1 rounded-control bg-mist-tint">
              <ProductPicture sku={sku} className="size-full" />
            </div>
            <span className="h-[4%] w-4/5 rounded-full bg-edge" />
            <span className="h-[4%] w-1/2 rounded-full bg-line" />
            <span className="mt-1 h-[13%] rounded-control bg-lagoon" />
          </div>
        ))}
      </div>
    </div>
  )
}
