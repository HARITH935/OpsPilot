import { isNewVisit } from '../data/visit'
import { gsap } from '../lib/gsap'
import { wantsLessMotion } from '../lib/motion'

const LONGEST = 1500 // ms
const FADE = 200

// Whatever happens to an animation, the shop comes into view
const atMost = (ms: number, work: Promise<unknown>): Promise<unknown> => Promise.race([work, new Promise((resolve) => setTimeout(resolve, ms))])

// Takes the loader away (shop/index.html). At the start of a visit it first draws the shop's mark to the end; a reload shows
// the shop at once. Whoever wants less motion never sees it (styles.css)
export async function endLoader(): Promise<void> {
  const loader = document.getElementById('loader')
  if (loader === null) return
  if (isNewVisit() && !wantsLessMotion()) {
    gsap.globalTimeline.pause() // what moves on the page behind it waits until it can be seen
    await atMost(LONGEST, Promise.allSettled(loader.getAnimations({ subtree: true }).map(({ finished }) => finished)))
    gsap.globalTimeline.resume()
    const faded = loader.animate({ opacity: [1, 0] }, { duration: FADE, fill: 'forwards' }).finished
    await atMost(2 * FADE, Promise.allSettled([faded]))
  }
  loader.remove()
}
