import { useEffect, useRef, useState, type ReactNode } from 'react'
import { ShopOrders } from '../components/ShopOrders'
import { Tape } from '../components/Tape'
import { REAL_SHOP } from '../config'
import { goOn, startReplay, stopReplay, useProgress, useReplay, type Progress, type Replay as Presses } from '../lib/replay'
import { clock, type Fact, type Story, type Try } from '../lib/story'
import { useSource, type Source } from '../lib/useSource'

// Wherever this page shows OpsPilot at work, it says this (deskbasket/src/first/FirstPage.tsx has the same words)
export const REPLAY_LINE = "OpsPilot's investigation is a replay of a recording from a real test run, shown faster than it happened. It is not live analysis."

const button = 'rounded-lg px-4 py-2.5 font-bold focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-sky-200'
const main = `${button} bg-sky-500 text-slate-950 hover:bg-sky-400`
const other = `${button} border border-slate-600 text-white hover:bg-slate-800`
const link = 'font-bold text-white underline underline-offset-4'
const command = 'rounded bg-slate-800 px-1.5 py-0.5 font-mono text-sm text-white'

const day = new Intl.DateTimeFormat('en-GB', { dateStyle: 'long', timeZone: 'UTC' })
const lasted = (from: string, to: string): string => {
  const seconds = Math.round((Date.parse(to) - Date.parse(from)) / 1000)
  return `${String(Math.floor(seconds / 60))} minutes and ${String(seconds % 60)} seconds`
}

// The start page where DeskBasket stands beside OpsPilot (Phase 18): the recorded bad release, played again. The visitor
// answers OpsPilot, and meanwhile the shop in the other tab has the same trouble
export function Replay({ source }: { source: Source<Story> }) {
  const state = useSource(source)
  return (
    <div>
      <h1 className="text-3xl leading-tight font-extrabold tracking-tight text-white sm:text-4xl">Watch OpsPilot find a bad release</h1>
      <p className="mt-3 text-slate-300">{REPLAY_LINE}</p>
      {state.status === 'loading' && <p className="mt-6 text-slate-400">Loading the recording…</p>}
      {state.status === 'error' && (
        <p role="alert" className="mt-6 rounded-xl bg-rust px-4 py-3 text-white">
          The recording can't be shown: {state.message}
        </p>
      )}
      {state.status === 'ready' && <Told story={state.data} />}
    </div>
  )
}

function Told({ story }: { story: Story }) {
  const replay = useReplay()
  const progress = useProgress(story, replay)
  return <Scene story={story} replay={replay} progress={progress} />
}

// Without a clock of its own, so that a test can look at any moment of it
export function Scene({ story, replay, progress }: { story: Story; replay: Presses | null; progress: Progress }) {
  const { recordedAt } = progress
  return (
    <>
      {/* On a phone the button comes first, and the empty tape can wait */}
      <div className={`mt-8 ${replay === null ? 'max-sm:hidden' : ''}`}>
        <div className="mb-3 flex flex-wrap items-baseline gap-x-3">
          <p className="text-3xl font-extrabold text-white tabular-nums">{clock(recordedAt ?? story.releasedAt)}</p>
          <p className="text-sm text-slate-300">{day.format(new Date(story.releasedAt))}, UTC</p>
          <p className="text-sm text-slate-300 sm:ml-auto">It took {lasted(story.releasedAt, story.healthyAt)}.</p>
        </div>
        <Tape story={story} recordedAt={recordedAt} />
      </div>
      <div className="mt-8 grid items-start gap-8 lg:grid-cols-[minmax(0,1fr)_320px]">
        {replay === null ? <Before story={story} /> : <Steps key={replay.faultId} story={story} startedAt={replay.startedAt} {...progress} />}
        <ShopOrders since={replay?.startedAt ?? null} />
      </div>
    </>
  )
}

function Before({ story }: { story: Story }) {
  const [blocked, setBlocked] = useState(false)
  return (
    <div className="max-w-[62ch]">
      <p className="text-lg text-slate-200">
        The shop runs well. At {clock(story.releasedAt)} a new version of its order service goes out, and it is a bad one. Start the replay, then place orders in
        the shop: some of them will fail.
      </p>
      {REAL_SHOP && (
        <p className="mt-3 text-lg text-slate-200">
          This time the shop is a real one, and a recording can't break it. Type <code className={command}>make bad-release</code> in the project's folder as well.
        </p>
      )}
      <button type="button" onClick={() => { setBlocked(!startReplay()) }} className={`${main} mt-5`}>
        Start the replay
      </button>
      {blocked && (
        <p role="alert" className="mt-4 rounded-xl bg-rust px-4 py-3 text-white">
          Your browser blocks storage, so the demo can't run here.
        </p>
      )}
    </div>
  )
}

function Steps({ story, startedAt, has, count }: { story: Story; startedAt: number } & Progress) {
  const { first, second } = story
  const list = useFollowed(startedAt)
  const [answered, setAnswered] = useState(false) // here and now, not before a reload
  const answer = (which: 'first' | 'second') => () => {
    setAnswered(true)
    goOn(which)
  }
  return (
    <div>
      <ol ref={list} aria-live="polite" className="grid">
        <Step at={story.releasedAt} bad>
          <Title>A new version of the order service goes out</Title>
          <p>From now on some orders fail.</p>
        </Step>
        {has('first alarm') && (
          <Step at={first.alarmAt}>
            <Title>OpsPilot notices by itself and looks for the cause</Title>
            <Facts facts={first.facts.slice(0, count('first fact'))} answered={has('first answer')} />
          </Step>
        )}
        {has('first answer') && (
          <Step at={first.answerAt}>
            <Answer look={first} yes="Yes, write the fix" decided={has('first decision')} onDecide={answer('first')}>
              In the test run a script played this person. It knew the real cause.
            </Answer>
          </Step>
        )}
        {has('first decision') && (
          <Step at={first.decisionAt}>
            <Title focused={answered}>You say no, as in the test run</Title>
            <p>The answer was wrong. The new version itself is the cause, and the way out is back to the old one. Meanwhile orders still fail.</p>
          </Step>
        )}
        {has('second alarm') && (
          <Step at={second.alarmAt}>
            <Title>The alarm comes again, and OpsPilot takes a fresh look</Title>
            <Facts facts={second.facts.slice(0, count('second fact'))} answered={has('second answer')} />
          </Step>
        )}
        {has('second answer') && (
          <Step at={second.answerAt}>
            <Answer look={second} yes="Yes, go back" decided={has('second decision')} onDecide={answer('second')} />
          </Step>
        )}
        {has('second decision') && (
          <Step at={second.decisionAt}>
            <Title focused={answered}>You say yes, as in the test run</Title>
          </Step>
        )}
        {has('back') && (
          <Step at={story.backAt}>
            <Title>The old version is back</Title>
            <p>Orders go through again.</p>
            {REAL_SHOP && (
              <p>
                So it was in the recording. For the real shop, type <code className={command}>make rollback</code> now.
              </p>
            )}
          </Step>
        )}
        {has('healthy') && (
          <Step at={story.healthyAt} last>
            <Title>The shop is healthy again</Title>
            <p>OpsPilot says so only after it has stayed healthy for {story.healthyMinutes} minutes.</p>
            <After story={story} />
          </Step>
        )}
      </ol>
      {!has('healthy') && (
        <button type="button" onClick={stopReplay} className="text-sm text-slate-300 underline underline-offset-4 hover:text-white sm:ml-[92px]">
          Stop the replay
        </button>
      )}
    </div>
  )
}

// The page grows downwards while it plays, and the newest step stays in sight: from the press that started it, and as long
// as the visitor doesn't scroll up to read
function useFollowed(startedAt: number) {
  const list = useRef<HTMLOListElement>(null)
  const height = useRef(0)
  useEffect(() => {
    const steps = list.current
    if (steps === null) return
    const justStarted = Date.now() - startedAt < 1000 // and not opened again in the middle of it
    const grown = new ResizeObserver(() => {
      const { bottom } = steps.getBoundingClientRect()
      const more = steps.offsetHeight - height.current
      const sawTheEnd = height.current === 0 ? justStarted : bottom - more < window.innerHeight
      height.current = steps.offsetHeight
      if (more > 0 && sawTheEnd) steps.lastElementChild?.scrollIntoView({ block: 'nearest', behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' })
    })
    grown.observe(steps)
    return () => {
      grown.disconnect()
    }
  }, [startedAt])
  return list
}

// `focused`: the button the visitor pressed is gone, so whoever uses the keyboard goes on from here
function Title({ focused = false, children }: { focused?: boolean; children: ReactNode }) {
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    if (focused) heading.current?.focus({ preventScroll: true })
  }, [focused])
  return (
    <h2 ref={heading} tabIndex={focused ? -1 : undefined} className="text-lg leading-snug font-bold text-white outline-none">
      {children}
    </h2>
  )
}

function Step({ at, bad = false, last = false, children }: { at: string; bad?: boolean; last?: boolean; children: ReactNode }) {
  return (
    <li className="grid scroll-mb-6 gap-x-5 sm:grid-cols-[72px_minmax(0,1fr)]">
      <p className="text-sm leading-7 text-slate-300 tabular-nums sm:text-right">{clock(at)}</p>
      <div className={`relative border-l-2 pb-7 pl-6 text-slate-200 ${last ? 'border-transparent' : 'border-slate-700'}`}>
        <span aria-hidden="true" className={`absolute top-1.5 -left-[9px] size-4 rounded-full border-2 ${bad ? 'border-rust-tint bg-rust' : 'border-sky-500 bg-slate-950'}`} />
        {children}
      </div>
    </li>
  )
}

// What it found. Once it has answered, also whether the answer rests on it
function Facts({ facts, answered }: { facts: Fact[]; answered: boolean }) {
  if (facts.length === 0) return null
  return (
    <>
      <ul className="mt-2 grid gap-2">
        {facts.map(({ text, used }) => (
          <li key={text}>
            {text}
            {answered && (
              <span className={`ml-2 inline-block rounded-full px-2 text-xs leading-5 font-bold ${used ? 'bg-sky-200 text-slate-950' : 'border border-slate-500 text-slate-200'}`}>
                {used ? 'used' : 'seen, not used'}
              </span>
            )}
          </li>
        ))}
      </ul>
      {answered && (
        <details className="mt-2 text-sm text-slate-300">
          <summary className="w-fit cursor-pointer underline-offset-4 hover:underline">The same lines as they were recorded</summary>
          <ul className="mt-2 grid gap-2">
            {facts.map(({ original }) => (
              <li key={original}>{original}</li>
            ))}
          </ul>
        </details>
      )}
    </>
  )
}

interface AnswerProps {
  look: Try
  yes: string
  decided: boolean
  onDecide: () => void
  children?: ReactNode
}

// OpsPilot's answer waits for a person. The recording knows only one way on from here, so the other button explains that
function Answer({ look, yes, decided, onDecide, children }: AnswerProps) {
  const [otherWay, setOtherWay] = useState(false)
  const press = (decision: Try['decision']) => () => {
    if (decision === look.decision) onDecide()
    else setOtherWay(true)
  }
  return (
    <div className="rounded-xl bg-slate-800 p-5">
      <Title>Its answer: {look.cause}</Title>
      <blockquote className="mt-2 max-w-[70ch] border-l-2 border-slate-500 pl-3">“{look.words}”</blockquote>
      <p className="mt-3">
        It is {Math.round(look.sure * 100)} % sure. Its plan: <b className="text-white">{look.plan}</b>.
      </p>
      {!decided && (
        <>
          <p className="mt-4">Nothing happens until a person says yes. Do you?</p>
          <div className="mt-3 flex flex-wrap gap-3">
            <button type="button" onClick={press('approved')} className={main}>
              {yes}
            </button>
            <button type="button" onClick={press('rejected')} className={other}>
              No, reject it
            </button>
          </div>
          <p role="status" className="mt-3 font-bold text-white empty:hidden">
            {otherWay && `In the test run the answer was ${look.decision === 'approved' ? 'yes' : 'no'}. The replay can only go on the way it really went.`}
          </p>
          {children !== undefined && <p className="mt-3 text-sm text-slate-300">{children}</p>}
        </>
      )}
    </div>
  )
}

function After({ story }: { story: Story }) {
  return (
    <div className="mt-4 rounded-xl border border-slate-700 p-5">
      <p>Now place one more order in the shop: it goes through{REAL_SHOP && ', if you have typed the command above'}.</p>
      <div className="mt-4 flex flex-wrap items-center gap-3">
        <a href="../shop/" target="_blank" rel="noopener" className={main}>
          Open the shop
        </a>
        <button type="button" onClick={() => { startReplay() }} className={other}>
          Play it again
        </button>
      </div>
      <p className="mt-4 text-sm">
        Everything OpsPilot wrote down: <a href={`#/incidents/${story.first.incidentId}`} className={link}>the first look</a>,{' '}
        <a href={`#/incidents/${story.second.incidentId}`} className={link}>the second look</a>. How often it is right:{' '}
        <a href="#/evals" className={link}>all its test results</a>. Where this was recorded:{' '}
        <a href={story.runUrl} target="_blank" rel="noreferrer" className={link}>the test run on GitHub</a>.
      </p>
    </div>
  )
}
