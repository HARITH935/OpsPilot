import { useCatalogue } from '../../data/catalogue'
import { search } from '../search'
import { LinkButton } from '../LinkButton'
import { HOME } from '../../lib/router'
import { Shelf } from './Shelf'

export function Search({ query }: { query: string }) {
  const { state, products } = useCatalogue()
  const count = search(products, query).length
  return (
    <>
      <h1 className="text-title break-words lg:text-title-wide">{query.trim() === '' ? 'All products' : `Results for "${query}"`}</h1>
      <p role="status" className="mt-2 min-h-[1.55em] text-muted">
        {state === 'ready' && count > 0 && `${String(count)} ${count === 1 ? 'product' : 'products'}`}
      </p>
      <div className="mt-4 sm:mt-6">
        <Shelf
          choose={(all) => search(all, query)}
          nothing={
            <>
              <p role="status" className="mb-4 text-heading leading-[1.4] break-words">
                No products match "{query}".
              </p>
              <LinkButton to={HOME}>Show all products</LinkButton>
            </>
          }
        />
      </div>
    </>
  )
}
