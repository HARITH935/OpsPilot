# ADR 0042 — DeskBasket: the shop gets a website of its own

- **Status:** Accepted (Harith, 2026-12-27 and 28: two connected apps on the real backend, "Vite, like OpsPilot", "Drawn
  animation", "Light shop", and "Yes, go on" to Phases 15 to 19 with GSAP, shadcn/ui, Playwright and axe-core)
- **Date:** 2026-12-28
- **Builds on:** [ADR 0016](0016-publish-without-a-cloud-vm.md) (the public page is static and only replays)
- **Changes:** a second website in the repo, six new libraries that ship with it, two test tools

## Context
OpsPilot watches a shop nobody could see. A visitor read "orders fail" without having ordered anything. DeskBasket is the
customer's side: browse, order, follow the order. One tab is the shop, the other is OpsPilot, and the same fault shows in
both.

## Decision
1. **A folder and a build of its own** (`deskbasket/`), not more pages in `dashboard/`. A customer must not download
   OpsPilot's charts and maps, and the two are meant to look like two products: the shop light, OpsPilot dark.
2. **Vite and React again, in the dashboard's versions.** Next.js was considered. Its strength is a server, and GitHub
   Pages has none; here it would be a second build tool to learn, for the same static files.
3. **One shop, two modes, chosen when it is built.** `demo` keeps pretend orders in the browser: what a public visitor can
   use. `live` talks to the real backend. There is no default, and a build without a mode stops. Every page says which one
   it is. A live shop never falls back to pretend data.
4. **Addresses behind the `#`** (`/shop/#/cart`), read by a small router in `src/lib/router.ts`: a plain file host can't
   answer for `/shop/orders/123`.
5. **Ten colours, one font, and tests that keep it so** (`tools/design.test.ts`). Tailwind's own colours, sizes and shadows
   are switched off, so a class like `bg-slate-200` does nothing.
6. **The new libraries**

   | Library | For | Licence |
   |---|---|---|
   | shadcn/ui parts (`@radix-ui/*`, `class-variance-authority`, `clsx`, `tailwind-merge`) | Buttons, cards, badges: copied into `src/components/ui` and restyled, so they are our code | MIT, Apache-2.0 |
   | `sonner` | Short messages ("That's all we have right now."), shadcn/ui's choice for them | MIT |
   | `lucide-react` | Icons | ISC |
   | `gsap` | Animation | GSAP's own: free on any website, not open source |
   | Manrope | The font, one file of 25 KB from our own address | OFL 1.1 |

   GSAP's terms forbid removing its notice and building a tool that competes with Webflow's animation editor. So the build
   keeps all copyright notices, and publishes every library's licence as `licenses.md`.
7. **Playwright and axe-core test every page** of both builds in a real browser, on a laptop's and a phone's screen:
   the mode is named, nothing scrolls sideways, no request goes to another host, and axe finds nothing to complain about.
   Neither ships.
8. **At most 200 KB of JavaScript** (gzip) before the shop shows; CI measures it. The empty frame needs 112.
9. **Pages never ask the network or the browser's storage themselves.** They know one interface (`ShopDataSource`); behind
   it is the backend or the pretend shop. The build keeps only one of the two, so a live shop has no pretend products to
   fall back to: a browser test looks for them in its files.
10. **An order has a key before it is sent** (`Idempotency-Key`), kept in the browser until the shop has answered with an
    order. A double tap, "Try again" and a reload all send the same key, and the backend makes one order of it.
11. **A pretend order is worked out from the time, not carried forward by timers.** Only placing an order writes anything
    down. So a reload or a sleeping laptop never stops one, and two tabs can't take the same step twice.
12. **A question that fails says nothing about the order.** The live shop asks once a second for a minute. Failed
    questions are repeated and at most mentioned; only the backend's own answer makes an order confirmed or cancelled.

## What to know
- **Nothing here is published yet.** The public page is still OpsPilot's alone; that changes in a later phase.
- **The live mode is for the author's own machine**, beside Docker Compose. There is no public server ([ADR 0016](0016-publish-without-a-cloud-vm.md)).
- **Two tabs that write at the same moment** need more than the browser's lock (Web Locks). It lets the next tab in before
  that tab has heard what was written: with four busy tabs, 2 of 100 changes were lost, and none when the lock was kept
  10 ms longer. `src/data/storage.ts` keeps it 50 ms.
- The question before "My orders" is cleared uses the browser's own `<dialog>`. It traps the focus and closes with Esc by
  itself; shadcn's dialog brings a library for the same.
- shadcn's newest parts import a package called `cn`. It isn't used: `src/lib/cn.ts` does the same in a few lines.

## Not chosen
- **A 3D shop (Spline):** the free plan has no code export, and a 3D library is several times the size limit.
- **Shop pages inside the dashboard:** one build and one look for two audiences.
- **A router or state library:** eight addresses and one cart don't need one.
