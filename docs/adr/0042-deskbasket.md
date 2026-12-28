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
   | shadcn/ui parts (`@radix-ui/*`, `class-variance-authority`, `clsx`, `tailwind-merge`) | Buttons, cards, dialogs: copied into `src/components/ui` and restyled, so they are our code | MIT, Apache-2.0 |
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

## What to know
- **Nothing here is published yet.** The public page is still OpsPilot's alone; that changes in a later phase.
- **The live mode is for the author's own machine**, beside Docker Compose. There is no public server ([ADR 0016](0016-publish-without-a-cloud-vm.md)).
- shadcn's newest parts import a package called `cn`. It isn't used: `src/lib/cn.ts` does the same in a few lines.

## Not chosen
- **A 3D shop (Spline):** the free plan has no code export, and a 3D library is several times the size limit.
- **Shop pages inside the dashboard:** one build and one look for two audiences.
- **A router or state library:** eight addresses and one cart don't need one.
