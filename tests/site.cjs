// Run with 'node --test tests/site.cjs'. Only the standard library is needed.
// Exercise the same source and data served by Pages, without a network or GUI.
"use strict";
const assert = require("node:assert/strict");
const {createHash, webcrypto} = require("node:crypto");
const {readFileSync, existsSync} = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const docs = path.join(__dirname, "..", "docs");
const data = file => readFileSync(path.join(docs, file), "utf8");
const json = file => JSON.parse(data(file));
const ui = json("ui.json"), profiles = json("printers.json"), reports = json("verification.json");

// Small event/markup fixture limited to the public site controls.
class Element {
  children = [];
  handlers = {};
  attrs = {};
  style = {setProperty() {}};
  value = "";
  constructor(tag) { this.tag = tag; }
  addEventListener(event, callback) { this.handlers[event] = callback; }
  fire(event) { return this.handlers[event]({target:this}); }
  replaceChildren(...items) { this.children = items; }
  append(...items) { this.children.push(...items); }
  setAttribute(name, value) { this.attrs[name] = value; }
  getAttribute(name) { return this.attrs[name]; }
  *walk() {
    yield this;
    for (const child of this.children) if (child instanceof Element) yield* child.walk();
  }
  all(tag) { return [...this.walk()].filter(el => el.tag === tag); }
  querySelector(tag) { return this.all(tag)[0]; }
  focus() {}
  scrollIntoView() {}
  close() { this.open = false; }
  showModal() { this.open = true; }
}

async function start(overrides = {}, hash = "") {
  const elements = new Map(), requests = [], window = new Element("window");
  for (const [markup, tag, id] of data("index.html").matchAll(/<(\w+)\s[^>]*?id="([\w-]+)"[^>]*>/g)) {
    assert(!elements.has(id), "Duplicate ID " + id);
    const el = new Element(tag);
    el.hidden = /\shidden\b/.test(markup);
    elements.set(id, el);
  }
  const get = id => { assert(elements.has(id), id); return elements.get(id); };
  get("filter").value = "all";
  const location = {hash};
  const history = {replaceState(_state, _title, url) { location.hash = url; }};
  const fetch = async name => {
    requests.push(name);
    assert(["ui.json","verification.json","printers.json","downloads.json"].includes(name));
    return {ok:overrides[name] !== null, json:async () => overrides[name] || json(name)};
  };
  const document = {getElementById:get, createElement:tag => new Element(tag)};
  vm.runInNewContext(data("site.js"), {document, window, location, history, fetch, crypto:webcrypto, Blob});
  await new Promise(resolve => setImmediate(resolve));
  return {get, location, window, requests};
}

test("theme and feature buttons open the corresponding demo images", async () => {
  const {get} = await start();
  assert.equal(get("theme").textContent, "Standard Dark");
  assert.equal(get("themes").children.length, ui.themes.length);
  for (const swatch of get("themes").children) {
    swatch.fire("click");
    assert.equal(get("theme").textContent, swatch.title);
    assert(existsSync(path.join(docs, get("preview").src)));
    assert.equal(get("themes").children.filter(el => el.attrs["aria-pressed"] === "true").length, 1);
  }
  get("enlarge").fire("click");
  assert(get("lightbox").open);
  assert.equal(get("large").src, get("preview").src);
  get("close").fire("click");
  assert(!get("lightbox").open);
  const screens = new Set();
  for (let i=0; i<4; i++) {
    get("tool-"+i).fire("click");
    assert.equal(get("tool-"+i).getAttribute("aria-pressed"), "true");
    get("inspect-example").fire("click");
    const file = get("large").src;
    assert.equal(file, get("feature-image").src);
    assert(existsSync(path.join(docs, file)));
    screens.add(file);
    get("close").fire("click");
  }
  assert.equal(screens.size, 4);
});

test("every model has a distinct link that opens the correct profile", async () => {
  const {get, location, window} = await start();
  const rows = get("rows");
  assert.equal(rows.children.length, 7);
  for (let i=0; !get("more").hidden && i<profiles.length; i++) get("more").fire("click");
  const links = new Map();
  for (const el of rows.children) {
    assert(el.all("a").some(link => link.href.startsWith("https://")));
    const ref = el.all("a").find(link => link.href.startsWith("#model-"));
    assert(ref);
    links.set(ref.href, el.querySelector("b").textContent);
  }
  assert.equal(links.size, profiles.length);
  for (const [ref, title] of links) {
    location.hash = ref;
    window.fire("hashchange");
    assert.equal(rows.children[0].querySelector("b").textContent, title);
    assert(rows.children[0].open);
  }
  get("query").value = "personal-search";
  get("query").fire("input");
  assert.equal(location.hash, "#printers");
  assert(!rows.querySelector("details"));
  rows.querySelector("a").fire("click");
  assert(get("other-printer").open);
  const first = await start({}, "#model-snapmaker-u1");
  assert.equal(first.get("rows").querySelector("b").textContent, "Snapmaker U1");
  assert(first.get("rows").children[0].open);
});

test("filters reflect the hardware reports, independent of model defaults", async () => {
  const {get} = await start();
  for (const value of ["camera","progress","discovery","mirror","tested","unreported","all"]) {
    get("filter").value = value;
    get("filter").fire("change");
    const expected = profiles.filter(p => {
      const report = reports[p.brand+" "+p.model];
      if (value === "all") return true;
      if (value === "tested") return !!report;
      if (value === "unreported") return !report;
      return report?.[value] === "Verified";
    }).length;
    assert.equal(get("count").textContent, expected === 1 ? "1 matching profile" :
      "Showing "+Math.min(7,expected)+" of "+expected+" profiles");
  }
  for (const [term, target] of [["kobra x","Anycubic Kobra X"],["u1","Snapmaker U1"],
    ["p2s","Bambu Lab P2S"],["a1 mini","Bambu Lab A1 mini"],["klipper","Snapmaker U1"]]) {
    get("query").value = term;
    get("query").fire("input");
    assert.equal(get("rows").querySelector("b").textContent, target);
  }
});

test("each desktop download has a matching release entry and checksum", async () => {
  const {get} = await start();
  const index = json("downloads.json");
  assert.equal(index.version, ui.version);
  const links = get("packages").all("a");
  const prefix = "https://github.com/postmanpat-303/printcam-station/releases/download/v"+ui.version+"/";
  assert.equal(get("sums").href, prefix+"SHA256SUMS.txt");
  assert.equal(links.length, 16);
  assert.deepEqual(links.map(a => a.href).sort(), Object.keys(index.files).map(file => prefix+file).sort());
  assert(links.every(a => a.getAttribute("aria-label").endsWith(" MB")));
  assert(!get("verify").hidden);
});

test("file comparison uses only local bytes and resets after success or failure", async () => {
  const index = json("downloads.json");
  const name = Object.keys(index.files)[0];
  const bytes = Buffer.from("test");
  index.files[name] = {bytes:bytes.length, sha256:createHash("sha256").update(bytes).digest("hex")};
  const {get, requests} = await start({"downloads.json":index});
  const picker = get("verify-file");
  const seen = requests.length;
  for (const [body, result] of [[bytes,/SHA-256 matches/], ["tes1",/checksum differs/], ["?",/size differs/]]) {
    picker.files = [new Blob([body])];
    picker.value = "local-file";
    await picker.fire("change");
    assert.match(get("verify-result").textContent, result);
    assert.equal(picker.value, "");
    assert(!picker.disabled);
    assert.equal(requests.length, seen);
  }
});

test("partial or stale Pages deployments leave all downloads available", async () => {
  for (const index of [null, {}, {version:"0.0.0"}, {version:ui.version, files:{}}]) {
    const {get} = await start({"downloads.json":index, "verification.json":null});
    assert.equal(get("packages").all("a").length, 16);
    assert(get("verify").hidden);
    assert.match(get("count").textContent, /unavailable/);
  }
});

function guide() {
  const elements = new Map(), skip = new Element("a"), win = new Element("window");
  const location = {hash:""};
  const doc = {
    createElement:tag => new Element(tag),
    getElementById:id => { assert(elements.has(id), id); return elements.get(id); },
    querySelector:selector => { assert.equal(selector,".skip"); return skip; }
  };
  const page = data("connect.html");
  assert.doesNotMatch(page, /<(form|input|textarea)\b/);
  assert.match(page, /connect-src 'none'/);
  for (const [_, tag, id] of page.matchAll(/<(\w+)\s[^>]*?id="([\w-]+)"[^>]*>/g)) {
    assert(!elements.has(id), "Duplicate ID " + id);
    elements.set(id, new Element(tag));
  }
  win.scrollTo = () => {};
  const clipboard = {writeText:async value => { clipboard.copied = value; }};
  const context = vm.createContext({document:doc, window:win, location, navigator:{clipboard}});
  vm.runInContext(data("connect.js"), context);
  return {
    routes:vm.runInContext("routes",context), get:doc.getElementById, clipboard,
    go(ref) { location.hash = ref; win.fire("hashchange"); }
  };
}

test("all guide pages are reachable, illustrated steps can be enlarged and shared", async () => {
  const {routes, get, go, clipboard} = guide();
  const visited = new Set(), pending = ["#start"];
  while (pending.length) {
    const ref = pending.pop();
    if (visited.has(ref)) continue;
    visited.add(ref);
    const page = routes[ref.slice(1)];
    assert(page, ref);
    go(ref);
    assert.equal(get("question").textContent, page.title);
    for (const group of ["choices","related"]) {
      for (const a of get(group).all("a")) {
        assert.match(a.href,/^#[a-z0-9-]+$/);
        pending.push(a.href);
      }
    }
    assert(Object.hasOwn(routes,page.parent));
    if (page.options) {
      assert(get("example").hidden);
      assert.equal(get("choices").children.length, page.options.length);
      continue;
    }
    assert(!get("example").hidden);
    assert(get("instructions").children.length >= 3);
    assert(page.items.every(item => item.split("*").length % 2 === 1),ref);
    get("inspect").fire("click");
    assert(get("lightbox").open);
    assert(existsSync(path.join(docs,get("large").src)));
    assert(get("large").alt.length > 10);
    get("close").fire("click");
    await get("copy-link").fire("click");
    assert.equal(clipboard.copied, "https://postmanpat-303.github.io/printcam-station/connect.html"+ref);
  }
  assert.equal(visited.size,Object.keys(routes).length);
  for (const ref of ["#constructor","#toString","#unknown-device","#invalid?private"]) {
    go(ref);
    assert.equal(get("question").textContent, routes.start.title);
    assert(get("tools").hidden);
  }
});

test("every published printer profile links to a real setup route", async () => {
  const {routes} = guide();
  const {get} = await start();
  for (let n=0; n<profiles.length && !get("more").hidden; n++) get("more").fire("click");
  const rows = get("rows").children;
  assert.equal(rows.length, profiles.length);
  for (const row of rows) {
    const link = row.all("a").find(a => a.href.startsWith("connect.html#"));
    assert(link, row.querySelector("b").textContent);
    assert(Object.hasOwn(routes,link.href.split("#")[1]));
  }
});

test("the desktop tour is opt-in and its chapters match the German subtitles", () => {
  const page = data("walkthrough.html");
  assert.match(data("index.html"), /href="walkthrough\.html"/);
  assert.match(page, /<video[^>]+controls[^>]+preload="none"/);
  assert.doesNotMatch(page, /autoplay/);
  assert.match(page, /kind="subtitles" srclang="de"/);
  const times = [...page.matchAll(/data-seconds="(\d+)"/g)].map(m => Number(m[1]));
  const cues = [...data("walkthrough.de.vtt").matchAll(/00:00:(\d+)\.000 --> 00:00:(\d+)\.000/g)];
  assert.equal(times.length, 8);
  assert.deepEqual(cues.map(m => Number(m[1])), times);
  assert.deepEqual(cues.map(m => Number(m[2])), [...times.slice(1), 48]);
  for (const [_, file] of page.matchAll(/(?:src|poster)="([\w.-]+)"/g)) {
    assert(existsSync(path.join(docs,file)), file);
  }
});
