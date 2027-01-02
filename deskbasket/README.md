# DeskBasket

The shop's own website: what a customer sees while OpsPilot watches from the other side. A pretend shop for desk gear;
nothing is sold. Why it is built this way: [ADR 0042](../docs/adr/0042-deskbasket.md).

**[Try it](https://harith935.github.io/OpsPilot/)**: find products, fill a cart, place an order and follow it until it is
confirmed or cancelled. OpsPilot's replay of a bad release makes orders fail here, and what you order shows up there. A
tour leads through the whole story.

## Run it
```bash
cd deskbasket
npm ci
npm run dev:demo        # http://localhost:5273/ and http://localhost:5273/shop/
```
`dev:live` is the same shop on the real backend: it expects the gateway on `localhost:8080`.

### With its real backend
With Docker, in the repo root:
```bash
make up && make web     # http://localhost:8080/
```
The [gateway](../services/api-gateway/README.md#the-shops-website) hands out this site and answers `/api` at the same address.
Orders go through the real services, and the bad release is a real one too: `make bad-release` switches it on, `make rollback`
off. OpsPilot's side is the same replay as in the demo and can neither break nor repair this shop, so the tour and the
replay say when to type which command.

### With OpsPilot beside it
```bash
npm ci --prefix ../dashboard
npm run build:demo && npm run build:site
npm run preview:site    # http://localhost:4173/
```
"Take the tour" on the first page leads through the whole story in six steps, from the first order to the last one after
the repair. Each step is done by itself when it has really happened.

**Recruiter mode**, the switch at the foot of every page of the shop, shows what is behind it: what OpsPilot was told about
an order, when it read it, and how the last ten tries to order went. While it is off, the shop says nothing of all that.

## Two modes
| | `demo` | `live` |
|---|---|---|
| Orders | Pretend, kept in the browser | Real ones in the backend |
| For | The public link | Your own computer, with Docker |
| A bad release | OpsPilot's replay makes 3 in 10 orders fail | `make bad-release` and `make rollback` |
| Nobody answers | Can't happen | A line on every page says so. It never shows pretend products instead |

The mode is set when the site is built (`VITE_DESKBASKET_MODE`), and there is no default: a build without it stops.

To see every way an order can go, open `/shop/#/test-controls` in the demo: it decides how the next order ends. The page
is in no menu, and the live shop's files don't contain it.

## Check it
```bash
npm run lint
npm test                                    # unit tests, and the rules of the look
npm run build:demo && npm run build:live    # into dist/demo and dist/live
npm run size                                # at most 200 KB of JavaScript before the shop shows
npm run build:site                          # the demo and OpsPilot at one address, into dist/site (see above)
npm run test:browser                        # every page of both builds in your own Chrome, laptop and phone size, and the
                                            # whole story across two tabs. Needs all three folders in dist/
SHOP_URL=http://localhost:8080/ npm run test:browser   # only the story with the real backend, after make up and make web.
                                            # It switches the bad release on and off, and stops the stock service for a while
```
CI runs the same on every pull request that touches this folder or `dashboard/`
([`ci-deskbasket`](../.github/workflows/ci-deskbasket.yml); the last one is the job `browser` in [`e2e`](../.github/workflows/e2e.yml)).

**A merge into `main` that changes either of them publishes both** ([`pages`](../.github/workflows/pages.yml)). The whole
story is played on exactly the files that go out, and once more on the public page.

## The connection to OpsPilot
Both apps have the same address, so they share the browser's storage, and there is no server between them.

| In the storage | Who writes it | What it says |
|---|---|---|
| `dbk.fault` | OpsPilot | Is the recorded bad version out, and since when? While it is, 3 of 10 pretend orders fail |
| `dbk.events` | The shop | The newest 200 things that happened to orders: placed, failed, confirmed, cancelled |
| `dbk.seen` | OpsPilot | When it read each of them |
| `dbk.replay` | OpsPilot | When the visitor started the replay and pressed its two buttons |

After writing, a page tells the other tabs to look again. A tab that was closed or asleep looks when it is back, so it
misses nothing. The names and shapes are in `src/shared/bridge.ts`; OpsPilot has a copy, and tests keep the two equal.

## What is where
| Path | What |
|---|---|
| `index.html`, `src/first/` | The first page, where both apps start, with the pulse of the last ten minutes |
| `shop/index.html`, `src/shop/` | The shop: frame, pages |
| `src/shop/Hero.tsx`, `src/shop/ParcelBox.tsx`, `src/components/Desk.tsx` | The three slides, the order as a parcel, the drawn desk |
| `src/components/TourCard.tsx`, `src/data/tour.ts` | The tour: its words, and when a step is done |
| `src/components/ui/` | shadcn/ui parts in the shop's own look |
| `src/data/` | Where the pages get everything: `live/` asks the backend, `pretend/` answers from the browser, and one line in `index.ts` picks by mode |
| `src/data/pretend/engine.ts` | The pretend shop's orders: every step worked out from the time |
| `src/data/pretend/badRelease.ts` | Which pretend orders fail while OpsPilot's replay has the bad version out |
| `src/data/following.ts` | Asks how an order is doing, once a second for a minute, and what it makes of the answers |
| `src/data/bridge.ts` | The shop's side of the connection: tells what happened to orders, reads whether a bad version is out |
| `src/data/trouble.ts` | When the shop says that ordering is having trouble, and when it stops saying so |
| `src/data/pulse.ts` | The last ten minutes as a picture: what happened to orders, and when the bad version was out |
| `src/shared/` | The contract between pages and data, and the cart's rules, without a page or a browser |
| `src/shop/texts.ts` | What the customer reads when an order doesn't go the usual way |
| `src/shop/pictures/` | The ten products, drawn in code. No picture files |
| `src/styles.css` | The look: ten colours, one font, sizes. Nothing else exists |
| `src/mode.ts` | Every text that differs between the two modes |
| `src/lib/gsap.ts` | The one door to the animation library: never for somebody who wants less motion, and undone when the page is left |
| `src/lib/` | The rest that no page owns: the router, money, times, joining class names |
| `tools/` | The mode check, the size check, the rules of the look as tests, and `site.ts`, which puts both apps at one address |
| `tests/` | The browser tests. `together.spec.ts` needs both apps, `real.spec.ts` also the real backend |
