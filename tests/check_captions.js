/* Check projector reading time, live deadlines and retention of the newest caption's pieces. */
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const page = fs.readFileSync(`${__dirname}/../web/captions.html`, 'utf8');
const script = page.slice(page.indexOf('<script>') + 8, page.lastIndexOf('</script>'));

function projector() {
  let now = 0, nextId = 0, source;
  const timers = new Map();
  const ids = Object.fromEntries(['cap', 'src', 'out', 'bar', 'showsrc', 'float', 'hint'].map(id => [id, {
    textContent: '', style: {}, checked: false, clientHeight: 500, offsetHeight: 0,
  }]));
  Object.defineProperty(ids.out, 'offsetHeight', {get: () => Math.ceil(ids.out.textContent.length / 20) * 250});
  const storage = new Map();
  const handlers = {};
  ids.bar.hidden = true;
  const context = {
    document: {getElementById: id => ids[id], documentElement:{classList:{add() {}}}},
    window: {top: null, nativeCaptions:true, isSecureContext: true}, localStorage: {getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value)},
    getComputedStyle: () => ({paddingTop: '0'}), addEventListener: (name,fn) => handlers[name] = fn,
    EventSource: class { constructor() {source = this; this.handlers = {};} addEventListener(name, cb) {this.handlers[name] = cb;} },
    setTimeout: (fn, delay) => {const id = ++nextId; timers.set(id, {fn, at: now + delay}); return id;},
    clearTimeout: id => timers.delete(id),
    location: {protocol: 'http:', hostname: 'localhost'}, console,
    performance: {now: () => now},
  };
  context.window.top = context.window;
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(__dirname + '/../web/caption-style.js', 'utf8'), context);
  vm.runInContext(script, context);
  function advance(ms) {
    const end = now + ms;
    while (true) {
      const entry = [...timers].sort((a, b) => a[1].at - b[1].at)[0];
      if (!entry || entry[1].at > end) break;
      timers.delete(entry[0]); now = entry[1].at; entry[1].fn();
    }
    now = end;
  }
  function caption(text, id, original) {
    if (original) source.onmessage({data: JSON.stringify({kind:"src", id:5, text:original})});
    source.handlers.caption({data: JSON.stringify({text, id, reply_to:5})});
  }
  function revoke(id) {source.handlers['caption-revoked']({data: JSON.stringify({id})});}
  function appearance(style) {
    const key = 'slashai.captionStyle';
    storage.set(key,JSON.stringify(style));
    handlers.storage({key, newValue:storage.get(key)});
  }
  return {ids, caption, advance, revoke, appearance};
}

const styled = projector();
styled.caption('First line', 'first');
assert(styled.ids.bar.hidden);
const base = parseFloat(styled.ids.cap.style.fontSize);
styled.advance(1000);
styled.caption('Second line', 'second');
styled.appearance({size:80, text:'#eedd99', original:'#99eedd', background:'#101020',
                   opacity:50, align:'left', weight:400});
assert.equal(styled.ids.cap.style.color, '#eedd99');
assert.equal(styled.ids.cap.style.backgroundColor, '#10102080');
assert.equal(styled.ids.cap.style.textAlign, 'left');
assert.equal(styled.ids.cap.style.fontWeight, 400);
assert.equal(styled.ids.src.style.color, '#99eedd');
assert.ok(Math.abs(parseFloat(styled.ids.cap.style.fontSize) - .8 * base) < 1);
assert.equal(styled.ids.out.textContent,'First line');
styled.advance(1500);
assert.equal(styled.ids.out.textContent,'Second line');
styled.appearance({size:999, text:'url(invalid)', align:'bad'});
assert.equal(styled.ids.cap.style.color,'#ffffff');
assert.equal(styled.ids.cap.style.textAlign,'center');
assert.equal(parseFloat(styled.ids.cap.style.fontSize),base);

// A long caption already fills the window, so a larger size must re-split it at once.
const resized = projector();
const {cap: box, out: words} = resized.ids;
Object.defineProperty(words, 'offsetHeight', {get: () => {
  const font = parseFloat(box.style.fontSize);
  return Math.floor(Math.ceil(words.textContent.length * font / 4000) * font * 1.2);
}});
resized.caption('The light shines in the darkness.', 'long');
assert.equal(words.textContent, 'The light shines in the darkness.');
resized.appearance({size:140});
assert.ok(Math.abs(parseFloat(box.style.fontSize) - 1.4 * base) < 1, 'size change waited for the next caption');
const seen = [words.textContent];
for (let i = 0; i < 3; i++) { resized.advance(5000); seen.push(words.textContent); }
assert.equal([...new Set(seen)].join(' '), 'The light shines in the darkness.', 'resizing lost words');
resized.appearance({size:60});
resized.advance(20000);
assert.equal(words.textContent, '', 'a resized caption must still clear');

const bilingual = projector();
bilingual.caption('Open the window.', 'window', '打开窗户。');
assert.equal(bilingual.ids.src.textContent, '');
bilingual.ids.showsrc.checked = true;
bilingual.ids.showsrc.onchange();
assert.equal(bilingual.ids.src.textContent, '打开窗户。', 'Show original missed the current sentence');
bilingual.advance(20000);
bilingual.ids.showsrc.onchange();
assert.equal(bilingual.ids.src.textContent, '', 'expired original reappeared');

const live = projector();
live.caption('For God so loved the world that he gave his only Son, so that everyone who believes in him may have eternal life.');
assert(live.ids.out.textContent.startsWith('For God so loved the world'));
live.advance(100);
live.caption('He gave his only Son.');
live.advance(100);
live.caption('Whoever believes in him shall have eternal life.');
live.advance(2500);
assert.equal(live.ids.out.textContent, 'Whoever believes in him shall have', 'newest waiting caption must reach the screen within 2.5 seconds');
live.advance(5000);
assert.equal(live.ids.out.textContent, 'eternal life.', 'the newest caption’s remaining piece must not be dropped');

const busy = projector();
busy.caption('For God so loved the world that he gave his only Son, so that everyone who believes in him may have eternal life.');
busy.advance(100); busy.caption('He gave his only Son.');
busy.advance(2000); busy.caption('The light shines in the darkness.');
busy.advance(500);
assert.equal(busy.ids.out.textContent, 'The light shines in the darkness.', 'new arrivals must not postpone the existing deadline');

const short = projector();
short.caption('For God so loved the world.');
short.advance(100); short.caption('He gave his only Son.');
assert.equal(short.ids.out.textContent, 'For God so loved the world.', 'a just-shown caption must remain visible');
short.advance(2399);
assert.equal(short.ids.out.textContent, 'For God so loved the world.');
short.advance(1);
assert.equal(short.ids.out.textContent, 'He gave his only Son.', 'the new caption must appear within 2.5 seconds');

const aged = projector();
aged.caption('For God so loved the world.');
aged.advance(2800); aged.caption('He gave his only Son.');
assert.equal(aged.ids.out.textContent, 'He gave his only Son.', 'an already readable line must give way immediately');

const sentences = projector();
sentences.caption('The light shines in the darkness.', 'translation:earlier');
sentences.advance(100);
sentences.caption('God is love.', 'translation:love');
sentences.advance(400);
sentences.caption('Abide in him.', 'translation:love');
sentences.caption('Love one another.', 'translation:love');
sentences.advance(2000);
assert.equal(sentences.ids.out.textContent, 'God is love.', 'the arriving translation must start with its first sentence');
sentences.advance(4999);
assert.equal(sentences.ids.out.textContent, 'God is love.', 'another sentence in the same translation does not cut the reading hold');
sentences.advance(1);
assert.equal(sentences.ids.out.textContent, 'Abide in him.', 'the middle sentence must not be skipped');
sentences.advance(5000);
assert.equal(sentences.ids.out.textContent, 'Love one another.', 'the remaining sentence must be shown');
sentences.caption('God abides in us.', 'translation:love');
sentences.advance(2500);
assert.equal(sentences.ids.out.textContent, 'Love one another.', 'a late sentence in the same response must not shorten the hold');
sentences.caption('He gave his only Son.', 'translation:son');
sentences.advance(2500);
assert.equal(sentences.ids.out.textContent, 'He gave his only Son.', 'newer translations supersede the old response queue');
sentences.advance(5000);
assert.equal(sentences.ids.out.textContent, 'He gave his only Son.', 'pieces dropped from an older translation do not return');

// A cancelled response must leave neither a visible piece nor a waiting one.
const cancelled = projector();
cancelled.caption('The light shines in the darkness.', 'translation:light');
cancelled.advance(100);
cancelled.caption('He gave his only Son.', 'translation:son');
cancelled.revoke('translation:light');
assert.equal(cancelled.ids.out.textContent, 'He gave his only Son.');
cancelled.caption('The Word was God.', 'translation:word');
cancelled.revoke('translation:word');
cancelled.advance(2500);
assert.equal(cancelled.ids.out.textContent, 'He gave his only Son.');
console.log('ok: stay-live projector captions and cancelled-response cleanup');
