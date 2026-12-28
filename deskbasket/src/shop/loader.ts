import { isNewVisit } from '../data/visit'
import { gsap } from '../lib/gsap'
import { wantsLessMotion } from '../lib/motion'

const LONGEST = 1500 // ms: whatever happens, the shop comes into view

// Takes the loader away (shop/index.html). At the start of a visit it first draws the shop's mark to the end; a reload shows
// the shop at once. Whoever wants less motion never sees it (styles.css)
export async function endLoader(): Promise<void> {
  const loader = document.getElementById('loader')
  if (loader === null) return
  if (isNewVisit() && !wantsLessMotion()) {
    gsap.globalTimeline.pause() // what moves on the page behind it waits until it can be seen
    const drawn = Promise.allSettled(loader.getAnimations({ subtree: true }).map(({ finished }) => finished))
    await Promise.race([drawn, new Promise((resolve) => setTimeout(resolve, LONGEST))])
    gsap.globalTimeline.resume()
    await loader.animate({ opacity: [1, 0] }, 200).finished.catch(() => undefined)
  }
  loader.remove()
}
