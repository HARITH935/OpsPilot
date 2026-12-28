import type { ShopDataSource } from '../shared/types'
import { liveSource } from './live/source'
import { pretendSource } from './pretend/source'

// The one place that knows both. The build puts the mode in here, so the other source never reaches the files: a live shop
// has no pretend products to fall back to.
export const source: ShopDataSource = import.meta.env.VITE_DESKBASKET_MODE === 'live' ? liveSource : pretendSource
