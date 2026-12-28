# DeskBasket

The shop's own website: what a customer sees while OpsPilot watches from the other side. A pretend shop for desk gear;
nothing is sold. Why it is built this way: [ADR 0042](../docs/adr/0042-deskbasket.md).

**Where it stands:** find products, fill a cart, place an order and follow it until it is confirmed or cancelled. The
connection to OpsPilot comes next.

## Run it
```bash
cd deskbasket
npm ci
npm run dev:demo        # http://localhost:5273/ and http://localhost:5273/shop/
```
`dev:live` is the same shop on the real backend: it expects the gateway on `localhost:8080`.

## Two modes
| | `demo` | `live` |
|---|---|---|
| Orders | Pretend, kept in the browser | Real ones in the backend |
| For | The public link | The author's machine |

The mode is set when the site is built (`VITE_DESKBASKET_MODE`), and there is no default: a build without it stops.

To see every way an order can go, open `/shop/#/test-controls` in the demo: it decides how the next order ends. The page
is in no menu, and the live shop's files don't contain it.

## Check it
```bash
npm run lint
npm test                                    # unit tests, and the rules of the look
npm run build:demo && npm run build:live    # into dist/demo and dist/live
npm run size                                # at most 200 KB of JavaScript before the shop shows
npm run test:browser                        # every page of both builds in your own Chrome, laptop and phone size
```
CI runs the same on every pull request that touches this folder ([`ci-deskbasket`](../.github/workflows/ci-deskbasket.yml)).

## What is where
| Path | What |
|---|---|
| `index.html`, `src/first/` | The first page, where both apps start |
| `shop/index.html`, `src/shop/` | The shop: frame, pages |
| `src/components/ui/` | shadcn/ui parts in the shop's own look |
| `src/data/` | Where the pages get everything: `live/` asks the backend, `pretend/` answers from the browser, and one line in `index.ts` picks by mode |
| `src/data/pretend/engine.ts` | The pretend shop's orders: every step worked out from the time |
| `src/data/following.ts` | Asks how an order is doing, once a second for a minute, and what it makes of the answers |
| `src/shared/` | The contract between pages and data, and the cart's rules, without a page or a browser |
| `src/shop/texts.ts` | What the customer reads when an order doesn't go the usual way |
| `src/shop/pictures/` | The ten products, drawn in code. No picture files |
| `src/styles.css` | The look: ten colours, one font, sizes. Nothing else exists |
| `src/mode.ts` | Every text that differs between the two modes |
| `src/lib/` | The router, the animation helper, joining class names |
| `tools/` | The mode check, the size check, the rules of the look as tests |
| `tests/` | The browser tests |
