# ADR 0042 — DeskBasket: the shop gets a website of its own

- **Status:** Accepted (Harith, 2026-12-27 and 28: two connected apps on the real backend, "Vite, like OpsPilot", "Drawn
  animation", "Light shop", and "Yes, go on" to Phases 15 to 19 with GSAP, shadcn/ui, Playwright and axe-core; on
  2026-12-30 the yes to publishing both behind one first page, Phase 20). Decisions 27 to 30 are from Phase 22 (2027-01-02)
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
13. **The two apps meet in the visitor's browser, not on a server.** They have one address, so they share the browser's
    storage. What counts lies there, under names that start with `dbk.`; a `BroadcastChannel` message only says "look now".
    A tab that was closed or asleep has missed nothing: it looks again when it is back.
14. **One contract, kept twice** (`deskbasket/src/shared/bridge.ts`, `dashboard/src/lib/bridge.ts`), because the two sites
    are built apart. A test in each fails when the copies differ, and `ci-deskbasket` runs for a change on either side.
15. **Only OpsPilot's replay breaks the pretend shop, and only while it is open.** The shop never decides that something is
    wrong. While the recorded bad version is out, 3 of 10 orders fail, as in the recording: always the first, fifth and
    eighth, so that everybody sees the same story. The replay repeats every minute that the version is still out. A shop that
    hears nothing for five minutes takes it for gone, so a closed OpsPilot tab can't leave it broken. The live shop ignores
    the replay: there, the bad version is a real one.
16. **The replay tells one recorded bad release and makes nothing up.** Every time, number and quote comes out of
    `dashboard/public/recorded/incidents.json`; if one is missing, the page says so instead of telling the story. It shows
    OpsPilot's wrong first answer and its rejection before the right one. The real times stand beside the steps: twelve
    minutes, played in thirty seconds plus the time the visitor takes for the two decisions.
17. **Beside the shop, OpsPilot wears the front page's dark teal.** `beside-the-shop.css` changes the values behind
    Tailwind's colour names, so no page had to change. A switch at build time (`VITE_WITH_SHOP`) turns on the look, the
    replay page and the connection. A build without it contains none of the three: that is the page on the cluster, where
    the real shop runs.
18. **Movement answers the visitor or shows what changed, and nobody has to have it.** Everything goes through one helper
    (`src/lib/gsap.ts`). For somebody who asks their computer for less motion it never starts: they see the final state at
    once. When a page is left, its movement ends with it; a browser test counts the frames the page still asks for.
19. **The desk and the parcel are drawn from the shop's own ten products**, as code. No picture files and no 3D library: the
    whole finish added 9 KB of JavaScript.
20. **The parcel is only a picture; the list of steps says the same in words**, and only the list is read out. The parcel
    always draws the state the order is in, and the animation leads there from the one before. So a reload never shows it
    half packed, and the live shop, which doesn't know the steps, shows a parcel that is being worked on.
21. **Recruiter mode is off until somebody asks for it.** Without it this is a shop like any other: a test reads every word
    on every page a customer can reach and finds no "fault" and no "OpsPilot". With it, each order says what OpsPilot was told and when it read
    it, and ten dots show how the last ten tries to order went.
22. **The tour watches and never acts.** A step is done when the thing has really happened: an order went through, the
    replay's bad version went out, "Try again" worked. So it can't break anything, both tabs are always at the same step, and
    a reload takes nothing away. The live shop has other words for it, because the replay can't break or repair a real shop.
23. **"Seen by OpsPilot" is OpsPilot's own word.** It writes down when it read each piece of the shop's news. Until then the
    shop says "Waiting", and after two seconds that the news is saved until OpsPilot is open.
24. **The pulse on the front page is drawn from what both apps wrote down**: the visitor's own orders of the last ten
    minutes, and the times at which the bad version came and went. Nothing in it is estimated.
25. **One public address with three pages:** `/` tells the story in a few words and opens the other two, `/shop/` is the shop,
    `/opspilot/` is the Command Center. Only at one address can the two meet (decision 13), and there is one link to share.
    The price: OpsPilot is one click further away than before. Its old links still lead to the right page, because the first
    page passes on everything that starts with `#/`. It also links to the code: whoever was sent only this address would
    find no way to it.
26. **What goes out is what was tested.** The `pages` workflow builds the site, plays the whole story in a browser on exactly
    these files, uploads them, and plays it once more on the public address. GitHub may hand out old copies of a page for ten
    minutes, and those would pass too. So the last check first waits until it gets the three pages this run has built.
27. **The live shop comes from the shop's own gateway** (Phase 22), and only in Docker Compose. Pages and `/api` then have one
    address: the browser lets them talk, and no other site may join in. A web server of its own would be one more container
    to start, for files that hardly ever change. On the cluster nothing changes ([ADR 0041](0041-the-command-center-on-the-cluster.md)).
28. **The live pages say what to type, and have no button for it.** OpsPilot's replay can neither break nor repair a real
    shop; `make bad-release` and `make rollback` do. A button would need an address that breaks the shop, and whoever finds
    that address could use it ([ADR 0048](0048-what-the-shop-may-count-on.md)). Everything that comes from the replay is
    called that, also the chip on the first page: "no fault" there says nothing about the real shop.
29. **When nobody answers, every page says so, and the shop keeps what it has.** The live shop asks for its products every 30
    seconds anyway, and that answer decides. 502, 503 and 504 count as no answer: they are the gateway's words for a service
    that is gone. An order that fails has its own message where it was placed.
30. **The story is played with the real backend too**, in a browser on GitHub's machine, for every change to the shop or its
    pages (the job `browser` of `e2e`). Nothing is pretended there and no clock is turned: the bad release is switched on,
    orders fail by chance, and at the end every order the customer saw must exist once in the backend, and none more.

## What to know
- **Public since 30 December 2026:** <https://harith935.github.io/OpsPilot/>. A change to `deskbasket/` or `dashboard/` that
  reaches `main` goes out at once.
- **The live mode is for your own computer** (`make up`, `make web`). There is no public server ([ADR 0016](0016-publish-without-a-cloud-vm.md)).
- **Two tabs that write at the same moment** need more than the browser's lock (Web Locks). It lets the next tab in before
  that tab has heard what was written: with four busy tabs, 2 of 100 changes were lost, and none when the lock was kept
  10 ms longer. `src/data/storage.ts` keeps it 50 ms.
- The question before "My orders" is cleared uses the browser's own `<dialog>`. It traps the focus and closes with Esc by
  itself; shadcn's dialog brings a library for the same.
- shadcn's newest parts import a package called `cn`. It isn't used: `src/lib/cn.ts` does the same in a few lines.
- **What the shop says about trouble comes from the visitor's own last three attempts to order**, in both modes. Ten minutes
  after the last failed one it says nothing any more: a failure from this morning is no news about now.
- **What the recording shows about OpsPilot:** before its wrong first answer it had already seen the new version and the
  front door's tripped circuit breaker, and used neither. The replay marks them "seen, not used".
- **No "hello" and no "are you there?" between the apps:** the storage answers both. OpsPilot's note of what it has read
  (decision 23) is the only answer there is.
- **How fast it is:** measured once with Lighthouse on its phone profile (slow 4G, a processor four times slower), which is
  no part of the project. Front page, shop and an order's page: performance 100, 99 and 99 of 100, accessibility 100 on
  all three, the same in three runs. At least 85 and 95 were asked for. CI holds the size and the accessibility rules, not the speed.
- **The opening** draws the shop's mark once per visit. Its two waits have a limit, so an animation that never reports its
  end can't leave a white page over the shop.
- Manrope lies in the repo twice, once per website, each with its licence.

## Not chosen
- **A 3D shop (Spline):** the free plan has no code export, and a 3D library is several times the size limit.
- **Shop pages inside the dashboard:** one build and one look for two audiences.
- **Another first page.** OpsPilot first, as before: most visitors would never find the shop. The shop first: it would look
  like just another shop. Two websites, each on its own: nobody would see that they belong together.
- **A router or state library:** eight addresses and one cart don't need one.
