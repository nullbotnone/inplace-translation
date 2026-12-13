/* The approved stay-live policy bounds waiting captions without changing sequential mode. */
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const page = fs.readFileSync(`${__dirname}/../web/captions.html`, 'utf8');
const script = page.slice(page.indexOf('<script>') + 8, page.lastIndexOf('</script>'));

function projector(every = false) {
  let now = 0, nextId = 0, source;
  const timers = new Map();
  const ids = Object.fromEntries(['cap', 'src', 'out', 'bar', 'showsrc', 'float', 'hint', 'every'].map(id => [id, {
    textContent: '', style: {}, checked: false, clientHeight: 500, offsetHeight: 0,
  }]));
  Object.defineProperty(ids.out, 'offsetHeight', {get: () => Math.ceil(ids.out.textContent.length / 20) * 250});
  const storage = new Map(every ? [['caption-every', '1']] : []);
  const context = {
    document: {getElementById: id => ids[id]},
    window: {top: null, isSecureContext: true}, localStorage: {getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value)},
    getComputedStyle: () => ({paddingTop: '0'}), addEventListener: () => {},
    EventSource: class { constructor() {source = this; this.handlers = {};} addEventListener(name, cb) {this.handlers[name] = cb;} },
    setTimeout: (fn, delay) => {const id = ++nextId; timers.set(id, {fn, at: now + delay}); return id;},
    clearTimeout: id => timers.delete(id),
    location: {protocol: 'http:', hostname: 'localhost'}, console,
    performance: {now: () => now},
  };
  context.window.top = context.window;
  vm.createContext(context); vm.runInContext(script, context);
  function advance(ms) {
    const end = now + ms;
    while (true) {
      const entry = [...timers].sort((a, b) => a[1].at - b[1].at)[0];
      if (!entry || entry[1].at > end) break;
      timers.delete(entry[0]); now = entry[1].at; entry[1].fn();
    }
    now = end;
  }
  function caption(text) {source.handlers.caption({data: JSON.stringify({text})});}
  return {ids, caption, advance};
}

const live = projector();
live.caption('For God so loved the world that he gave his only Son, so that everyone who believes in him may have eternal life.');
assert(live.ids.out.textContent.startsWith('For God so loved the world'));
live.advance(100);
live.caption('He gave his only Son.');
live.advance(100);
live.caption('Whoever believes in him shall have eternal life.');
live.advance(2500);
assert(live.ids.out.textContent.startsWith('Whoever believes in him'), 'newest waiting caption must reach the screen within 2.5 seconds');

const busy = projector();
busy.caption('For God so loved the world that he gave his only Son, so that everyone who believes in him may have eternal life.');
busy.advance(100); busy.caption('He gave his only Son.');
busy.advance(2000); busy.caption('The light shines in the darkness.');
busy.advance(500);
assert.equal(busy.ids.out.textContent, 'The light shines in the darkness.', 'new arrivals must not postpone the existing deadline');

const shortEvery = projector(true);
shortEvery.caption('For God so loved the world.');
shortEvery.advance(100); shortEvery.caption('He gave his only Son.');
assert.equal(shortEvery.ids.out.textContent, 'For God so loved the world.', 'sequential mode must not immediately replace a short caption');
shortEvery.advance(4900);
assert.equal(shortEvery.ids.out.textContent, 'He gave his only Son.');

const every = projector(true);
every.caption('For God so loved the world that he gave his only Son, so that everyone who believes in him may have eternal life.');
every.advance(100);
every.caption('He gave his only Son.');
every.advance(100);
every.caption('Whoever believes in him shall have eternal life.');
const seen = [every.ids.out.textContent];
for (let i = 0; i < 8; i++) { every.advance(5000); seen.push(every.ids.out.textContent); }
assert(seen.includes('He gave his only Son.'), 'sequential mode must show the first waiting caption');
assert(seen.some(text => text.startsWith('Whoever believes in him')), 'sequential mode must show the following caption');
console.log('ok: stay-live and sequential projector captions');
