import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { openPage, settle } from './testdata/page.js'

const LOCKED = readFileSync(new URL('./testdata/locked.capslap.json', import.meta.url), 'utf8')
const PASSWORD = 'k7mq-x2fp-9tza-hw4c'
const OPEN = JSON.stringify({ segments: [{ startMs: 0, endMs: 1000, text: 'Hello' }] })

let loads = 0
/** The page itself, started anew. */
async function start(address) {
  const page = openPage(address)
  await import(`./review.js?${loads++}`)
  await settle()
  page.video = () => page.ids['pick-video'].fire('change', { target: { files: [new File(['v'], 'talk.mp4')] } })
  page.open = (text, name = 'a.capslap.json') =>
    page.ids['pick-captions'].fire('change', { target: { files: [new File([text], name)] } })
  page.type = async (text) => {
    const box = page.ids['cue-list'].children[0].querySelector('.text')
    box.value = text
    await box.fire('input')
    // The draft of a locked file is locked first, which takes a moment.
    for (let i = 0; i < 100; i++) {
      await settle()
      if ([...page.storage.values()].some((v) => v !== page.before)) break
    }
  }
  page.kept = () => [...page.storage.values()].map((v) => JSON.parse(v))
  page.download = async () => {
    await page.ids.download.click()
    return JSON.parse(await page.saved.at(-1).text())
  }
  return page
}

for (const [what, broken] of [
  ['is not JSON', '{"segments": ['],
  ['has no captions', '{"a": 1}'],
  ['has odd captions', '{"segments": [1]}'],
  ['has a wrong password', null],
]) {
  test(`a file that ${what} leaves the locked one it was opened over locked`, async () => {
    const page = await start()
    await page.video()
    await page.open(LOCKED)
    page.ids.password.value = PASSWORD
    await page.ids.unlock.fire('submit')
    await settle()
    assert.equal(page.ids['load-error'].textContent, '')

    if (broken) await page.open(broken, 'broken.json')
    else {
      await page.open(LOCKED)
      page.ids.password.value = 'wrong'
      await page.ids.unlock.fire('submit')
    }
    assert.notEqual(page.ids['load-error'].textContent, '')

    await page.type('a secret correction')
    assert.equal((await page.download()).format, 'capslap-locked')
    const kept = page.kept()
    assert.ok(kept.length)
    for (const draft of kept) assert.equal(draft.format, 'capslap-locked')
  })
}

test('an open file opened over a locked one is not locked', async () => {
  const page = await start()
  await page.video()
  await page.open(LOCKED)
  page.ids.password.value = PASSWORD
  await page.ids.unlock.fire('submit')
  await page.open(OPEN)
  assert.equal((await page.download()).segments[0].text, 'Hello')
})

/** The page as the portal opens it; `answers` are the portal's to each review. */
async function fromPortal(answers) {
  const sent = []
  globalThis.fetch = async (url, options) => {
    if (!options) return new Response(OPEN, { headers: { 'Captions-Version': '7' } })
    sent.push({ url, version: new Headers(options.headers).get('Captions-Version'), body: JSON.parse(options.body) })
    return answers.shift()
  }
  const query = new URLSearchParams({ video: '/v/file', captions: '/v/captions', submit: '/v/review' })
  const page = await start(`http://portal.test/review/?${query}`)
  page.send = async () => {
    await page.ids.send.click()
    return page.ids.summary.textContent
  }
  return { page, sent }
}

test('a review says which captions it was made from, and goes on from itself', async () => {
  const taken = (version) => Response.json({ ok: true }, { headers: { 'Captions-Version': version } })
  const { page, sent } = await fromPortal([taken('8'), taken('9')])
  assert.match(await page.send(), /Thank you/)
  await page.type('Hello again')
  assert.match(await page.send(), /Thank you/)
  assert.deepEqual(sent.map((s) => s.version), ['7', '8'])
  assert.equal(sent[1].body.segments[0].text, 'Hello again')
})

test('a review of captions that have changed is kept, and the page says why', async () => {
  const { page } = await fromPortal([Response.json({ error: 'x' }, { status: 412 }), new Response('', { status: 500 })])
  await page.type('my correction')
  const changed = await page.send()
  assert.match(changed, /changed/i)
  assert.match(changed, /download/i)
  assert.match(JSON.stringify(page.kept()), /my correction/)
  assert.notEqual(await page.send(), changed)
})
