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
byId("enlarge").addEventListener("click", () => {
  byId("large").src = byId("preview").src;
  byId("large").alt = byId("preview").alt;
  box.showModal();
});
byId("close").addEventListener("click", () => box.close());
box.addEventListener("click", event => { if (event.target === box) box.close(); });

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
  for (const [platform, intro, groups] of formats) {
    const item = create("article");
    item.append(create("h3", platform), create("p", intro));
    for (const [arch, target, files] of groups) {
      const row = create("div","","links");
      for (const [title, extension] of files) {
        const a = create("a",title);
        a.href = base+"PrintCam-Station-"+version+"-"+target+extension;
        a.setAttribute("aria-label","Download "+platform+" "+arch+" "+title);
        row.append(a);
      }
      item.append(create("span", arch, "option-label"),row);
    }
    cards.push(item);
  }
  byId("sums").href = base+"SHA256SUMS.txt";
  byId("packages").replaceChildren(...cards);
}

function catalogue(entries, evidence, connections) {
  const tested = Object.keys(evidence);
  const title = p => [p.brand,p.model].join(" ");
  const score = p => tested.includes(title(p)) ? tested.indexOf(title(p)) : tested.length;
  const clean = s => s.toLowerCase().replace(/[^a-z0-9+]/g,"");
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
      panel.append(create("p",test.summary),create("p",[test.date, test.platform, "Firmware "+test.firmware.toLowerCase(),"PrintCam "+test.version].join("   ·   ")));
    } else {
      panel.append(create("p","No hardware report yet. Try Check before saving a direct connection."));
    }
    if (p.brand==="Anycubic" && p.adapter==="kobra") {
      panel.append(create("p","For the usual cloud setup, open Anycubic Slicer Next on Windows, select Workbench and play the camera. Choose Slicer window in PrintCam."));
    }
    panel.append(create("p",driver.guidance));
    const a=create("a","View the model specification ↗");
    if (p.source.startsWith("https://")) { a.href=p.source; panel.append(a); }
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
      if (["camera","mirror"].includes(option) && report?.[option]!=="Verified") return false;
      const keywords=[title(p),connections[p.adapter].label,...(p.codes||[]),p.adapter==="snap" ? "klipper moonraker" : "",p.adapter==="octo" ? "marlin" : ""].join(" ").toLowerCase();
      return words.every(w => /^[a-z]$/.test(w) ? keywords.split(/[^a-z0-9]+/).some(s=>s.startsWith(w)) : clean(keywords).includes(w));
    });
    function priority(p) {
      return [title(p),p.model,...(p.codes||[])].some(s=>clean(s)===clean(search)) ? 0 : 1;
    }
    if (search) matches.sort((a,b)=>priority(a)-priority(b));
    const count=Math.min(limit,matches.length);
    byId("count").textContent="Showing "+count+" of "+matches.length+" profiles";
    const nodes=matches.slice(0,limit).map(item);
    if (!nodes.length) nodes.push(create("p","No matching profile. Try a shorter name or use Connect by IP in the desktop app.","limits"));
    else if (nodes.length===1 && search) nodes[0].open=true;
    byId("rows").replaceChildren(...nodes);
    more.hidden=limit>=matches.length;
    more.textContent="Show "+Math.min(matches.length-count,15)+" more";
  }
  query.addEventListener("input",()=>update(true));
  filter.addEventListener("change",()=>update(true));
  more.addEventListener("click",()=>{
    const old=limit;
    limit+=15;
    update(false);
    byId("rows").children[old]?.querySelector("summary")?.focus({preventScroll:true});
  });
  update(true);
}
async function load(file) {
  const response = await fetch(file);
  if (!response.ok) throw new Error("Missing file");
  return response.json();
}
Promise.all(["ui.json","printers.json","verification.json"].map(load)).then(([ui,models,tests]) => {
  downloads(ui.version);
  themes(ui.themes);
  catalogue(models,tests,ui.adapters);
}).catch(() => {
  byId("count").textContent="Interactive list unavailable. The full model catalogue and release files are linked below.";
});
