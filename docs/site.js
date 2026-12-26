"use strict";

const byId = id => document.getElementById(id);
const create = (kind, text = "", style = "") => {
  const node = document.createElement(kind);
  if (text) node.textContent = text;
  if (style) node.className = style;
  return node;
};
const repo = "https://github.com/postmanpat-303/printcam-station";

function themes(items) {
  function show(index) {
    const name = items[index].name;
    byId("theme").textContent = name;
    byId("preview").src = "preview-" + index + ".jpg";
    byId("preview").alt = "Four simulated printer views in the " + name + " theme";
    Array.from(byId("themes").children).forEach((el, i) => {
      el.setAttribute("aria-pressed", String(i === index));
    });
  }
  items.forEach((theme, i) => {
    const button = create("button", "", "swatch");
    button.title = theme.name;
    button.type = "button";
    button.setAttribute("aria-label", theme.name);
    button.style.setProperty("--chip", theme.accent);
    button.style.setProperty("--tone", theme.secondary);
    button.addEventListener("click", () => show(i));
    byId("themes").append(button);
  });
  show(0);
}
const box = byId("lightbox");
function enlarge(source) {
  byId("large").src = source.src;
  byId("large").alt = source.alt;
  box.showModal();
}
byId("enlarge").addEventListener("click", () => enlarge(byId("preview")));
byId("close").addEventListener("click", () => box.close());
box.addEventListener("click", event => { if (event.target === box) box.close(); });

const features = [
  ["Mini wall", "mini-wall", "Four simulated prints in a compact window", "Layout → Open mini wall"],
  ["Printer details", "details", "Simulated U1 hotends, temperature history and separate camera and status checks", "Enlarge a tile and press D"],
  ["Layer viewer", "layers", "Simulated layer 90 of a three-gear print", "Demo → G-code → Drive gears"],
  ["Activity", "activity", "Simulated paused print and a recovered connection", "Activity → Overview"]
];

function showExample(index) {
  const [name, image, alt, hint] = features[index];
  byId("feature-image").src = image + ".jpg";
  byId("feature-image").alt = alt;
  byId("feature-name").textContent = name;
  byId("feature-hint").textContent = hint;
  byId("inspect-example").setAttribute("aria-label", "Enlarge the " + name + " example");
  features.forEach((_, i) => byId("tool-"+i).setAttribute("aria-pressed", String(i===index)));
}
features.forEach((_,i) => byId("tool-"+i).addEventListener("click", () => showExample(i)));
byId("inspect-example").addEventListener("click", () => enlarge(byId("feature-image")));

function downloads(version) {
  const base = repo + "/releases/download/v" + version + "/";
  const formats = [
    ["Windows", "Pick the installer or unzip the whole portable folder.", [
      ["64-bit PC", "Windows-x64", [["Setup EXE","-Setup.exe"],["Portable ZIP","-Portable.zip"]]]
    ]],
    ["macOS", "Choose the chip in About This Mac. Drag the app into Applications.", [
      ["Apple silicon", "macOS-arm64", [["DMG",".dmg"],["ZIP",".zip"]]],
      ["Intel", "macOS-x64", [["DMG",".dmg"],["ZIP",".zip"]]]
    ]],
    ["Linux", "Choose a package for your distribution or extract the archive.",
      [["PC · x64","Linux-x64"],["ARM64","Linux-arm64"]].map(pair => [
        ...pair, [["AppImage",".AppImage"],["DEB",".deb"],["RPM",".rpm"],["Arch",".pkg.tar.zst"],["tar.gz",".tar.gz"]]
      ])]
  ];
  const cards = [];
  const packages = new Map();
  for (const [platform, intro, groups] of formats) {
    const item = create("article");
    item.append(create("h3", platform), create("p", intro));
    for (const [arch, target, files] of groups) {
      const row = create("div","","links");
      for (const [title, extension] of files) {
        const a = create("a",title);
        const file = "PrintCam-Station-"+version+"-"+target+extension;
        a.href = base + file;
        packages.set(file,a);
        a.setAttribute("aria-label","Download "+platform+" "+arch+" "+title);
        row.append(a);
      }
      item.append(create("span", arch, "option-label"),row);
    }
    cards.push(item);
  }
  byId("sums").href = base+"SHA256SUMS.txt";
  byId("packages").replaceChildren(...cards);
  enableFileCheck(version, packages).catch(() => { byId("verify").hidden = true; });
}

// Release metadata is a local Pages asset. No installed version checks or
// network requests for user-selected files. A missing manifest disables this
// optional comparison while leaving all the normal download links intact.
async function enableFileCheck(version, packages) {
  const index = await load("downloads.json");
  if (index.version !== version || !index.files || packages.size !== 16) return;
  const records = [];
  for (const [file, link] of packages) {
    const entry = index.files[file];
    if (!entry || !Number.isSafeInteger(entry.bytes) || entry.bytes <= 0 ||
        !/^[0-9a-f]{64}$/.test(entry.sha256)) return;
    records.push({file, link, bytes:entry.bytes, sha256:entry.sha256});
  }
  for (const item of records) {
    const size = Math.round(item.bytes / 1e6) + " MB";
    item.link.title = item.file + " · " + size;
    item.link.append(create("span",size));
    item.link.setAttribute("aria-label",item.link.getAttribute("aria-label")+" · "+size);
  }
  if (!globalThis.crypto?.subtle || !globalThis.Blob?.prototype.arrayBuffer) return;
  const picker = byId("verify-file");
  const result = byId("verify-result");
  function message(text, state="") {
    result.textContent = text;
    result.className = state;
  }
  picker.addEventListener("change", async () => {
    const file = picker.files[0];
    if (!file) return;
    picker.disabled = true;
    try {
      const options = records.filter(entry => entry.bytes === file.size);
      if (!options.length) {
        message("The size differs from every v"+version+" download. Choose the original, unextracted file or check its version.", "caution");
        return;
      }
      if (file.size > 256 * 1024 * 1024) {
        message("Use the SHA-256 list below for large files.");
        return;
      }
      message("Comparing the file on this device…");
      const hash = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
      const hex = Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2,"0")).join("");
      const match = options.find(item => item.sha256 === hex);
      if (match) message("SHA-256 matches " + match.file, "match");
      else message("The checksum differs. Do not run this file. Download a fresh copy from the GitHub release.", "caution");
    } catch {
      message("Could not read the file here. You can compare it with the SHA-256 list below.", "caution");
    } finally {
      picker.value = "";
      picker.disabled = false;
    }
  });
  byId("verify").hidden = false;
}

function setupGuide(profile) {
  if (profile.brand === "Anycubic") return "anycubic";
  if (profile.brand === "Bambu Lab") return "bambu";
  return ({
    snap:"snapmaker", moon:"moonraker", qidi:"moonraker", octo:"usb",
    prusa:"prusalink", creality:"creality", creality2:"creality", sdcp:"sdcp",
    flash:"flashforge", ulti:"ultimaker", camera:"camera", rrf:"duet"
  })[profile.adapter] || "start";
}

function catalogue(entries, evidence, connections) {
  const tested = Object.keys(evidence);
  const title = p => [p.brand,p.model].join(" ");
  const fragment = p => "#model-" + title(p).toLowerCase().replace(/\+/g,"-plus").replace(/[^a-z0-9]+/g,"-").replace(/-+$/,"");
  const score = p => tested.includes(title(p)) ? tested.indexOf(title(p)) : tested.length;
  const clean = s => s.toLowerCase().replace(/plus/g,"+").replace(/[^a-z0-9+]/g,"");
  const order = entries.slice().sort((a,b) => score(a)-score(b) || title(a).localeCompare(title(b)));
  const query = byId("query"), filter = byId("filter"), more = byId("more");
  let limit = 7;

  function status(label,value) {
    const el = create("span","","result"+(value==="Verified" ? " ok" : ""));
    el.append(create("small",label), value || "Unverified");
    return el;
  }

  function item(p) {
    const test = evidence[title(p)];
    const driver = connections[p.adapter];
    const expanded = create("details");
    const top = create("summary");
    const panel = create("div","","details");
    const fallback = p.adapter==="camera" ? "External only" : "Unverified";
    top.append(create("b",title(p)),
      status("Discovery",test?.discovery || (driver.discover ? "Unverified" : "Manual")),
      status("Direct camera",test?.camera || fallback),
      status("Direct print data",test?.progress || (p.adapter==="camera" ? "—" : "Unverified")),
      status("Windows slicer",test?.mirror || (["Bambu Lab","Anycubic"].includes(p.brand) ? "Unverified" : "—")));
    panel.append(create("strong", [p.process || "FDM", p.volume.join(" × ")+" mm",driver.label].join("   ·   ")));
    if (p.note) panel.append(create("p",p.note));
    if (p.camera) panel.append(create("p",p.camera));
    if (test) {
      panel.append(create("p",test.summary),create("p",[test.date, test.platform, "Firmware "+test.firmware.toLowerCase(),"PrintCam "+test.version].join("   ·   "),"report-meta"));
    } else {
      panel.append(create("p","No hardware report yet. Try Check before saving a direct connection."));
    }
    const help = create("div","","setup-hint");
    help.append(create("b", "Try this connection"));
    if (p.brand === "Anycubic" && p.adapter === "kobra") {
      help.append(create("p", "With the usual cloud setup, open Anycubic Slicer Next on Windows, select Workbench and play the camera. Choose Slicer window in PrintCam."));
    } else if (p.brand === "Bambu Lab") {
      help.append(create("p","Check Discovery first. If you already watch this printer in Bambu Studio on Windows, Slicer window can show that view."));
    } else if (p.adapter === "prusa") {
      help.append(create("p","Look in Discovery or enter the printer’s local address. PrusaLink supplies job data. The camera needs its own local feed."));
    }
    help.append(create("p", p.adapter==="kobra" ? "For a direct connection, use Anycubic LAN only if LAN Mode is already on. Switching modes disconnects Anycubic Cloud and remote mobile control." : driver.guidance));
    const links=create("div","","model-links");
    const guide=create("a","Show setup steps →");
    guide.href="connect.html#"+setupGuide(p);
    guide.setAttribute("aria-label","Show setup steps for "+title(p));
    links.append(guide);
    const a=create("a","Model specification ↗");
    if (p.source.startsWith("https://")) { a.href=p.source; links.append(a); }
    const model=create("a","Link to this model");
    model.href=fragment(p);
    model.setAttribute("aria-label","Link to "+title(p));
    links.append(model);
    panel.append(help,links);
    expanded.append(top,panel);
    return expanded;
  }

  function update(reset) {
    if (reset) limit=7;
    const search = query.value.toLowerCase().trim();
    const words=search.split(/\s+/).map(clean).filter(Boolean);
    const option=filter.value;
    const matches=order.filter(p => {
      const report=evidence[title(p)];
      if (option==="unreported" && report) return false;
      if (option==="tested" && !report) return false;
      if (["camera","mirror","progress","discovery"].includes(option) && report?.[option]!=="Verified") return false;
      const keywords=[title(p),connections[p.adapter].label,...(p.codes||[]),["snap","moon","qidi"].includes(p.adapter) ? "klipper moonraker fluidd mainsail" : "",p.adapter==="octo" ? "marlin octopi" : "", p.process || "FDM"].join(" ").toLowerCase();
      return words.every(w => /^[a-z]$/.test(w) ? keywords.split(/[^a-z0-9]+/).some(s=>s.startsWith(w)) : clean(keywords).includes(w));
    });
    function priority(p) {
      return [title(p),p.model,...(p.codes||[])].some(s=>clean(s)===clean(search)) ? 0 : 1;
    }
    if (search) matches.sort((a,b)=>priority(a)-priority(b));
    const count=Math.min(limit,matches.length);
    byId("count").textContent = matches.length === 1 ? "1 matching profile" : "Showing " + count + " of " + matches.length + " profiles";
    const nodes=matches.slice(0,limit).map(item);
    if (!nodes.length) {
      const empty = create("p","No matching profile. Try a shorter name or check a different filter. ","limits");
      const help = create("a","Use a local connection instead →");
      help.href="#other-printer";
      help.addEventListener("click",()=>{byId("other-printer").open=true;});
      empty.append(help);
      nodes.push(empty);
    } else if (nodes.length===1 && search) nodes[0].open=true;
    byId("rows").replaceChildren(...nodes);
    more.hidden=limit>=matches.length;
    more.textContent="Show "+Math.min(matches.length-count,15)+" more";
  }
  function manualChange() {
    // Only public catalogue slugs appear in shared URLs. Keep typed searches local.
    if (location.hash.startsWith("#model-")) history.replaceState(null, "", "#printers");
    update(true);
  }
  function applyLink() {
    if (location.hash === "#other-printer") {
      byId("other-printer").open = true;
      return;
    }
    const choice = order.find(p => fragment(p) === location.hash);
    if (!choice) return;
    filter.value = "all";
    query.value = title(choice);
    update(true);
    const first = byId("rows").children[0];
    first.open = true;
    byId("printers").scrollIntoView();
  }
  query.addEventListener("input",manualChange);
  filter.addEventListener("change",manualChange);
  more.addEventListener("click",()=>{
    const old=limit;
    limit+=15;
    update(false);
    byId("rows").children[old]?.querySelector("summary")?.focus({preventScroll:true});
  });
  update(true);
  window.addEventListener("hashchange",applyLink);
  applyLink();
}
async function load(file) {
  const response = await fetch(file);
  if (!response.ok) throw new Error("Missing file");
  return response.json();
}
// The catalogue and its evidence may be unavailable independently. Keep the
// release links usable if a single data file is missing or still being cached.
const uiData = load("ui.json");
uiData.then(ui => {
  if (!/^\d+\.\d+\.\d+$/.test(ui.version)) throw new Error("Missing version");
  downloads(ui.version);
  byId("version").textContent = "v" + ui.version;
  byId("version").href = repo + "/releases/tag/v" + ui.version;
  byId("release-label").textContent = "PrintCam Station " + ui.version;
  themes(ui.themes);
}).catch(() => {
  byId("version").textContent = "GitHub Releases";
});
Promise.all([uiData,load("printers.json"),load("verification.json")]).then(([ui,models,tests]) => {
  byId("profile-count").textContent = String(models.length);
  catalogue(models,tests,ui.adapters);
}).catch(() => {
  byId("count").textContent="The list is unavailable. Use the catalogue link or the app’s model finder.";
});
