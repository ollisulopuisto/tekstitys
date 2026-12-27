import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { test } from 'node:test'

const FOLDERS = ['./', '../../../review/'].map((path) => new URL(path, import.meta.url))
const files = (end) =>
  FOLDERS.flatMap((folder) =>
    readdirSync(folder)
      .filter((name) => name.endsWith(end) && !name.endsWith('.test.js'))
      .map((name) => [name, readFileSync(new URL(name, folder), 'utf8')])
  )

test('no script moves the page smoothly: it cannot know about reduced motion', () => {
  assert.ok(files('.js').length > 5)
  for (const [name, text] of files('.js')) assert.doesNotMatch(text, /['"]smooth['"]|\.animate\(/, name)
})

/** The stylesheet without what holds only when the person has not asked for less motion. */
function always(css) {
  let kept = ''
  let rest = css
  for (;;) {
    const at = rest.search(/@media[^{]*prefers-reduced-motion:\s*no-preference[^{]*\{/)
    if (at < 0) return kept + rest
    kept += rest.slice(0, at)
    let i = rest.indexOf('{', at)
    let depth = 1
    while (depth) depth += { '{': 1, '}': -1 }[rest[++i]] || 0
    rest = rest.slice(i + 1)
  }
}

test('what moves in a stylesheet stands still with reduced motion', () => {
  assert.equal(always('a{} @media (prefers-reduced-motion: no-preference) { b { c: d } } e{}').replace(/\s/g, ''), 'a{}e{}')
  for (const [name, text] of files('.css'))
    assert.doesNotMatch(always(text), /scroll-behavior:\s*smooth|[\s;{](transition|animation)[-\w]*:/, name)
})

test('a jump the person asked for still glides', () => {
  const css = Object.fromEntries(files('.css'))['portal.css']
  assert.match(css, /scroll-behavior:\s*smooth/)
})
