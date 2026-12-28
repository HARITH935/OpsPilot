import { expect, it } from 'vitest'
import { PRODUCTS } from '../data/pretend/products'
import { CATEGORIES } from './categories'
import { DESCRIPTIONS } from './descriptions'
import { PICTURES } from './pictures/pictures'
import { search } from './search'

const products = PRODUCTS.map((product) => ({ ...product, reserved: 0, available: product.stock }))
const found = (query: string) => search(products, query).map(({ name }) => name)

it('finds products by the words of their name', () => {
  expect(found('key')).toEqual(['Mechanical Keyboard'])
  expect(found('  HUB usb ')).toEqual(['USB-C Hub'])
  expect(found('zzz')).toEqual([])
  expect(found('')).toHaveLength(10)
})

it('has a category, a picture and a description for each of the ten, and each in one category only', () => {
  const skus = PRODUCTS.map(({ sku }) => sku).sort()
  expect(CATEGORIES.flatMap((category) => category.skus).sort()).toEqual(skus)
  expect(Object.keys(PICTURES).sort()).toEqual(skus)
  expect(Object.keys(DESCRIPTIONS).sort()).toEqual(skus)
})

it('claims nothing about buyers, ratings, discounts or delivery', () => {
  const claims = /best.?sell|rating|review|stars?\b|customers? (love|like)|popular|discount|% off|sale\b|deliver|selling fast/i
  expect(Object.values(DESCRIPTIONS).filter((text) => claims.test(text ?? ''))).toEqual([])
})
