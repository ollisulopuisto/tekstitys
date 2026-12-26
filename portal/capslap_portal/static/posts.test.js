import assert from 'node:assert/strict'
import { mock, test } from 'node:test'
import { openPage, settle } from '../../../review/testdata/page.js'

openPage('http://portal.test/s/token/e/1')
const { postsEditor } = await import('./posts.js')

const post = (body, updatedAt, more = {}) => ({ title: '', body, updatedAt, updatedBy: 'Olli', approvedAt: null, ...more })

/** The editor with a portal behind it that answers when told to. */
function open(posts = {}) {
  mock.timers.reset()
  mock.timers.enable({ apis: ['setTimeout'] })
  const stored = { ...posts }
  const calls = []
  const ask = (kind) => (id, given, basedOn) =>
    new Promise((answer, refuse) => {
      const call = { kind, id, given, basedOn: kind === 'save' ? given.basedOn : basedOn }
      call.ok = async () => {
        const at = (stored[id]?.updatedAt || 0) + 1
        stored[id] = kind === 'save' ? post(given.body, at) : { ...stored[id], approvedAt: given ? 99 : null }
        answer(stored[id])
        await settle()
      }
      call.changed = async (theirs) => {
        stored[id] = theirs
        refuse(Object.assign(new Error('changed'), { post: theirs }))
        await settle()
      }
      call.fail = async () => {
        refuse(new Error('offline'))
        await settle()
      }
      calls.push(call)
    })
  const el = postsEditor({ platforms: ['tiktok', 'instagram', 'x'], posts }, { save: ask('save'), approve: ask('approve') })
  const page = {
    calls,
    text: () => el.all((e) => e.tagName === 'TEXTAREA')[0],
    tick: () => el.all((e) => e.attributes.type === 'checkbox' || e.type === 'checkbox')[0],
    says: () => el.textContent,
    button: (label) => el.all((e) => e.tagName === 'BUTTON' && e.textContent === label)[0],
    tab: async (name) => {
      page.button(name).click()
      await settle()
    },
    type: async (text) => {
      page.text().value = text
      page.text().fire('input')
      await settle()
    },
    wait: async () => {
      mock.timers.tick(700)
      await settle()
    },
  }
  return page
}

for (const slow of [false, true]) {
  test(`a text stays with its service when the tab changes ${slow ? 'before' : 'after'} the answer`, async () => {
    const page = open({ instagram: post('for instagram', 5) })
    await page.type('for tiktok')
    await page.tab('Instagram')
    await page.wait()
    assert.equal(page.calls.length, 1)
    if (!slow) await page.calls[0].ok()
    assert.equal(page.text().value, 'for instagram')
    assert.equal(page.calls[0].id, 'tiktok')
    assert.equal(page.calls[0].given.body, 'for tiktok')

    await page.tab('TikTok')
    assert.equal(page.text().value, 'for tiktok')
    if (slow) await page.calls[0].ok()
    assert.equal(page.text().value, 'for tiktok')

    await page.tab('Instagram')
    await page.type('for instagram!')
    await page.wait()
    assert.deepEqual([page.calls[1].id, page.calls[1].given.body], ['instagram', 'for instagram!'])
    assert.equal(page.calls[1].basedOn, 5)
  })
}

test('saves of one text go one at a time, each from the last', async () => {
  const page = open()
  await page.type('a')
  await page.wait()
  await page.type('ab')
  await page.wait()
  assert.equal(page.calls.length, 1, 'the second waits for the first')
  assert.equal(page.calls[0].basedOn, null)
  await page.calls[0].ok()
  assert.equal(page.calls[1].basedOn, 1)
  assert.equal(page.calls[1].given.body, 'ab')
  assert.equal(page.text().value, 'ab')
})

test('a text that could not be saved is still there after another tab', async () => {
  const page = open()
  await page.type('mine')
  await page.wait()
  await page.calls[0].fail()
  assert.match(page.says(), /Could not save/)
  await page.tab('X')
  await page.tab('TikTok')
  assert.equal(page.text().value, 'mine')
})

for (const choice of ['Use mine', 'Use theirs']) {
  test(`a text someone else changed meanwhile: ${choice}`, async () => {
    const page = open({ tiktok: post('old', 1) })
    await page.type('mine')
    await page.wait()
    await page.calls[0].changed(post('theirs', 2))
    assert.equal(page.text().value, 'mine')
    assert.match(page.says(), /theirs/, 'their text can be read')
    page.button(choice).click()
    await settle()
    if (choice === 'Use mine') {
      assert.deepEqual([page.calls[1].given.body, page.calls[1].basedOn], ['mine', 2])
      await page.calls[1].ok()
      assert.equal(page.text().value, 'mine')
    } else {
      assert.equal(page.calls.length, 1)
      assert.equal(page.text().value, 'theirs')
    }
    assert.equal(page.button(choice), undefined)
  })
}

test('an approval is of the text on the page, saved first', async () => {
  const page = open({ tiktok: post('old', 1) })
  await page.type('new')
  page.tick().checked = true
  page.tick().fire('change')
  await settle()
  assert.deepEqual(page.calls.map((c) => c.kind), ['save'])
  await page.calls[0].ok()
  assert.deepEqual([page.calls[1].kind, page.calls[1].given, page.calls[1].basedOn], ['approve', true, 2])
  await page.calls[1].ok()
  assert.equal(page.tick().checked, true)
})

test('nothing is approved when the text could not be saved', async () => {
  const page = open({ tiktok: post('old', 1) })
  await page.type('new')
  page.tick().checked = true
  page.tick().fire('change')
  await settle()
  await page.calls[0].fail()
  assert.equal(page.calls.length, 1)
  assert.equal(page.tick().checked, false)
})

test('a text that changed before the approval is shown, not approved', async () => {
  const page = open({ tiktok: post('old', 1) })
  page.tick().checked = true
  page.tick().fire('change')
  await settle()
  assert.equal(page.calls[0].basedOn, 1)
  await page.calls[0].changed(post('theirs', 2))
  assert.equal(page.text().value, 'theirs')
  assert.equal(page.tick().checked, false)
  assert.match(page.says(), /changed/i)
})
