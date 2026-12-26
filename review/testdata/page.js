/**
 * As much of a web page as the tests need: elements that remember what was put in
 * them, and call what listens to them. `openPage` puts one in place of the browser's.
 */
export class FakeElement {
  constructor(tag = 'div') {
    Object.assign(this, { tagName: tag.toUpperCase(), nodes: [], listeners: {}, attributes: {}, parts: {} })
    Object.assign(this, { dataset: {}, style: {}, value: '', hidden: false, disabled: false, checked: false, paused: true })
    const names = new Set()
    this.classList = {
      add: (name) => names.add(name),
      remove: (name) => names.delete(name),
      contains: (name) => names.has(name),
      toggle: (name, on = !names.has(name)) => (on ? names.add(name) : names.delete(name)),
    }
  }
  get children() {
    return this.nodes.filter((n) => n instanceof FakeElement)
  }
  get textContent() {
    return this.nodes.map((n) => (n instanceof FakeElement ? n.textContent : n)).join('')
  }
  set textContent(text) {
    this.nodes = [String(text)]
  }
  append(...nodes) {
    this.nodes.push(...nodes)
  }
  replaceChildren(...nodes) {
    this.nodes = nodes
  }
  setAttribute(name, value) {
    this.attributes[name] = String(value)
  }
  addEventListener(type, listener) {
    ;(this.listeners[type] ||= []).push(listener)
  }
  /** What a person does: `el.fire('input')`. Waits for whatever that starts. */
  fire(type, event = {}) {
    const full = { target: this, preventDefault() {}, ...event }
    return Promise.all((this.listeners[type] || []).map((listener) => listener(full)))
  }
  click() {
    return this.fire('click')
  }
  // A part of a page is made when it is first asked for.
  querySelector(selector) {
    return (this.parts[selector] ||= new FakeElement())
  }
  querySelectorAll() {
    return []
  }
  cloneNode() {
    return new FakeElement()
  }
  contains() {
    return false
  }
  scrollIntoView() {}
  focus() {}
  select() {}
  pause() {}
  /** Every element inside, however deep, that `is` true for. */
  all(is) {
    return this.children.flatMap((child) => [...(is(child) ? [child] : []), ...child.all(is)])
  }
}

/** Put a page at `address` in place. Returns it: `ids`, `storage`, `saved` files. */
export function openPage(address = 'http://portal.test/review/') {
  const page = { ids: {}, storage: new Map(), saved: [] }
  const body = new FakeElement('body')
  const byId = (id) => (page.ids[id] ||= new FakeElement())
  byId('cue-template').content = { firstElementChild: new FakeElement('li') }
  const put = (name, value) => Object.defineProperty(globalThis, name, { value, configurable: true, writable: true })
  put('document', {
    body,
    activeElement: body,
    documentElement: new FakeElement('html'),
    getElementById: byId,
    querySelectorAll: () => [],
    createElement: (tag) => new FakeElement(tag),
    addEventListener() {},
  })
  put('window', new FakeElement())
  put('location', new URL(address))
  put('navigator', { language: 'en-GB' })
  put('localStorage', {
    getItem: (key) => page.storage.get(key) ?? null,
    setItem: (key, value) => page.storage.set(key, String(value)),
    removeItem: (key) => page.storage.delete(key),
  })
  URL.createObjectURL = (blob) => `blob:${page.saved.push(blob)}`
  URL.revokeObjectURL = () => {}
  return page
}

/** Let everything that has been answered be dealt with. */
export async function settle() {
  for (let i = 0; i < 20; i++) await new Promise((done) => setImmediate(done))
}
