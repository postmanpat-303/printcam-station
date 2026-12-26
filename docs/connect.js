"use strict";

// Each fragment is a fixed guide page. No printer data, forms, storage or web requests.
const choose = (title, intro, options, parent="start") => ({title, intro, options, parent});
const steps = (title, intro, image, items, note, parent, related=[]) =>
  ({title, intro, image, items, note, parent, related});
const address = "Open *Add printer* and choose *Connect by IP*. Enter the private address of the device running the service.";
const check = "Select *Check and preview*. Review the printer response and camera separately. Choose *Connect* when you recognise the result.";
const camera = "For pictures, add a separate private camera URL in the connection settings.";
const windowNote = "Leave the correct printer selected and its video playing. Keep the slicer open and avoid switching tabs. The mirrored area can show other window content. PrintCam cannot confirm freshness or record this view.";
const relatedCamera = ["camera", "Use a separate camera"];
const relatedDiscovery = ["discovery", "Try Discovery"];
const relatedHelp = ["problem", "Troubleshoot a tile"];
const relatedModel = ["profile", "Find an unlisted model"];
const relatedIP = ["address", "Connect by IP"];
const routes = {
  start:choose("What can you open now?", "Choose the closest match. These steps show how to connect from the desktop app using your current printer settings.", [
    ["browser", "A printer dashboard", "Mainsail, Fluidd, OctoPrint, PrusaLink or Duet Web Control"],
    ["brand", "The manufacturer’s app or slicer", "Snapmaker, Bambu Lab, Anycubic, Creality and more"],
    ["address", "I know a network address", "An IP address, port or a local name such as octopi.local"],
    ["camera", "A separate camera", "A local JPEG, MJPEG or H.264 RTSP feed"],
    ["missing", "I can’t find my printer", "Try Discovery, a new model or a USB-connected printer"],
    ["problem", "I have a tile that isn’t working", "Fix a missing picture, frozen view or unavailable progress"]
  ]),
  browser:choose("Which dashboard do you use?", "The service running on your printer or print server determines the connection. The slicer’s G-code flavour alone cannot tell you.", [
    ["moonraker", "Fluidd or Mainsail", "Klipper with Moonraker"],
    ["octoprint", "OctoPrint", "Including printers running Marlin"],
    ["prusalink", "PrusaLink", "Local login or existing API key"],
    ["duet", "Duet Web Control", "Standalone RepRapFirmware 3"],
    ["address", "I’m unsure", "Check an address for Klipper or OctoPrint"],
    ["brand", "A manufacturer’s interface", "Check the printer family"]
  ]),
  brand:choose("Which printer family?", "Start with the connection that is already available. Direct video and print progress depend on the exact model and firmware.", [
    ["snapmaker", "Snapmaker U1", "Direct snapshots and job status"],
    ["bambu", "Bambu Lab", "Bambu Studio or direct LAN"],
    ["anycubic", "Anycubic", "Slicer Next or existing LAN mode"],
    ["creality", "Creality", "Creality LAN or an existing Moonraker server"],
    ["prusalink", "Prusa", "Local PrusaLink"],
    ["flashforge", "Flashforge", "Compatible local printers with LAN access"],
    ["sdcp", "ELEGOO or another SDCP 3 model", "Use the advertised service when available"],
    ["ultimaker", "UltiMaker", "An existing standalone local service"],
    ["moonraker", "QIDI or another Klipper printer", "For printers already exposing Moonraker"],
    ["cloud", "Something else", "Cloud-only, unlisted or restricted cameras"]
  ]),
  missing:choose("What do you have to hand?", "You can explore the demo first. No accounts or printer details are needed to try it.", [
    ["discovery", "A printer on my network", "Start with local announcements"],
    ["profile", "A model name", "Check the built-in list and optional online profiles"],
    ["usb", "A USB or SD-card printer", "OctoPrint, an existing Marlin bridge or a camera"],
    ["demo", "No printer nearby", "Try four simulated printers offline"]
  ]),
  problem:choose("What’s missing?", "Open an enlarged tile and press D for Printer details. Look at the time of the last image and the last status report.", [
    ["video", "I see progress but no video", "Check the camera path, angle and picture age"],
    ["progress", "I see video but no progress", "Check the print server separately"],
    ["frozen", "The view is frozen or wrong", "Check the direct stream or the selected slicer tab"],
    ["pairing", "I’m asked to connect again", "Check local access, changed addresses and pairing"],
    ["missing", "The tile disappeared", "Look for a local service or add a device again"],
    ["layers", "The layer viewer isn’t following", "Check the selected job and layer reporting"]
  ]),
  bambu:choose("How do you watch your Bambu?", "The Windows slicer option can keep your current cloud setup. A direct connection depends on local access and firmware.", [
    ["studio", "Bambu Studio on Windows", "Use the existing Device view"],
    ["bambu-lan", "I have local access", "Try Bambu LAN with the printer’s access code"],
    ["cloud", "Only in the mobile app", "Check available local or external camera options"]
  ],"brand"),
  anycubic:choose("How do you watch your Anycubic?", "Leave the printer in its current mode. On a Kobra X, switching to LAN mode disconnects Anycubic Cloud and remote mobile control.", [
    ["slicer-next", "Slicer Next on Windows", "Use Workbench and keep cloud mode"],
    ["anycubic-lan", "LAN mode is already on", "Try the experimental local connection"],
    ["cloud", "Only in the mobile app", "Options for other operating systems and cloud setups"]
  ],"brand"),

  discovery:steps("Listen for your printer.", "Use the desktop app on the same trusted local network as your printer.", "discovery", [
    "Open *Discovery*. Enable *Find printers automatically on this network* and choose *Save and find* if needed.",
    "Look at *Seen this session*. An open service can join the wall automatically. Select its entry to view the printer.",
    "For *Setup needed*, verify the address against the printer before entering a local key. If a previously removed printer is missing, choose *Show removed printers again*. Otherwise, try *Connect by IP*."
  ], "Online model lookup is optional. Turning it off leaves local discovery available. Some cloud services never announce a local printer.", "missing", [relatedIP,relatedModel]),
  address:steps("Try the address you know.", "Use the printer’s private IPv4 address or its print server address. The actual connection check runs in the app.", "ip", [
    address,
    "Include any known port or service path. For a name such as octopi.local, select *Find local IP* and review the result. Use the complete service root for multiple printers on one server.",
    "Leave *Recognise Klipper or OctoPrint at this address* on for those services. For another known protocol, select it under *Connection*.",
    check
  ],"Avoid passwords, tokens and public web addresses. Use the app’s separate login fields when a service needs access.", "start", [["browser","Choose a dashboard"],relatedDiscovery,relatedCamera]),
  moonraker:steps("Connect with Moonraker.", "Use the local Klipper service behind Fluidd or Mainsail. A Snapmaker U1 has a dedicated connection.", "ip", [
    address,
    "Choose *Klipper / Moonraker*. Include the service port if known. The default is 7125. For a QIDI profile, check the configured Fluidd port.",
    "If the service normally needs a key, enable *This print server needs an API key*. Enter the key only after checking the address.",
    check
  ],"Use Camera angle on the tile to choose a named server camera. If the camera is on another host, add its private URL yourself.", "browser", [["snapmaker","Snapmaker U1"],relatedCamera,relatedHelp]),
  octoprint:steps("Connect through OctoPrint.", "This works with printers already connected to OctoPrint, including many Marlin setups.", "octo", [
    "In *Add printer*, search for *OctoPrint*, select it and choose *Continue*. Use the address of the computer running OctoPrint.",
    "Enter the port or path prefix where needed. If OctoPrint requires authentication, select the API key option and use a read-only application key.",
    check
  ],"If job information works but the picture is missing, check the OctoPrint webcam configuration or supply a separate camera URL.", "browser", [relatedCamera,relatedHelp]),
  prusalink:steps("Use your local PrusaLink login.", "PrusaLink can provide job progress. For this connection, pictures come from a separate local camera.", "prusa", [
    "Choose *Add printer* and search for *PrusaLink*. Choose *Continue* and enter the printer’s local address.",
    "Under *PrusaLink login*, choose the username and password shown by PrusaLink or an existing API key. "+camera,
    check
  ],"Use the local credentials for that printer. Leave Prusa Connect account details out of the form.", "browser", [relatedCamera,relatedHelp]),
  duet:steps("Read a standalone Duet.", "This route needs a standalone RepRapFirmware 3 controller with an open local object model.", "ip", [
    address,
    "Under *Connection* select *Duet / RepRapFirmware*. "+camera,
    check
  ],"Password-protected and single-board computer connections are unsupported here. Keep existing access protections in place.", "browser", [relatedCamera,relatedHelp]),
  camera:steps("Add the picture on its own.", "A compatible local camera can work even if your printer is missing from the list.", "camera", [
    "Open *Add printer → Connect by IP*. Set *Connection* to *Network camera*.",
    "Paste the private camera URL into *Camera URL*. Use an existing JPEG, MJPEG or H.264 RTSP stream over TCP. Choose a display name.",
    check
  ],"A camera alone has no job data. URLs containing logins or tokens are unsupported. Keep camera protection enabled. Use a direct stream instead of a cloud viewing page.", "start", [["browser","Add progress too"],relatedDiscovery,relatedHelp]),
  profile:steps("Find a model or its service.", "New printer names can appear before there is evidence that a particular camera works.", "models", [
    "Select *Add printer* and search by brand or model. Read the hardware notes for any match.",
    "If it is missing, choose *Find a profile*. Similar names are suggestions. For optional online checks, enable *Check online for new printer models* in *Discovery*.",
    "Confirm the model and the available connection. Use *Connect by IP* if the printer already exposes a compatible service."
  ],"Online profiles can describe a build volume, nozzles or G-code. They cannot enable a closed camera. Public profile requests to GitHub can reveal the requested brand or model.", "missing", [relatedIP,["brand","Check a printer family"]]),
  usb:steps("Use the service you already have.", "A bare USB or SD-card printer has no network camera or job service by itself.", "ip", [
    "If OctoPrint already manages your printer, choose *OctoPrint (including Marlin)* in *Connect by IP*.",
    "For an existing read-only Marlin TCP bridge, select *Marlin report stream* and enter the bridge’s IP and port. The bridge must already publish temperature and progress messages.",
    "If neither is available, a *Network camera* can still show the bed. Check the preview before saving."
  ],"PrintCam does not open a USB serial port or send G-code. It only listens to an existing Marlin report stream.", "missing", [["octoprint","OctoPrint setup"],relatedCamera]),
  demo:steps("Try a four-printer workshop.", "Explore the main controls with simulated cameras and jobs before you connect anything.", "preview-0", [
    "Choose *Try the demo* on the empty wall or *Demo* below your existing wall. Press *1* to enlarge a camera.",
    "Use the wheel to zoom, drag to move and press *0* to fit. Press *D* to open *Printer details* and try *Demo layers*.",
    "Return with *Esc*. Open *Activity* to see an example pause. Exit the demo when you are ready."
  ],"For a completely separate offline session, start the app with the --demo option. Opening Demo from a running wall keeps your existing connections active in the background.", "missing", [relatedDiscovery,["layers","Layer viewer help"]]),

  snapmaker:steps("Connect a Snapmaker U1.", "Start with Snapmaker LAN. Two U1 printers supplied snapshots, progress and all four nozzle readings on Windows during our hardware check.", "snap", [
    "Open *Discovery*. If the U1 is already on the wall, open its tile. For a second U1, look for a separate entry.",
    "If it is missing, choose *Add printer → Snapmaker U1 → Continue*. Select *Snapmaker LAN* and enter the printer’s local address.",
    check,
    "Give each printer a different display name. Press *D* on an enlarged tile to check all available nozzle readings."
  ],"The U1 can provide snapshots even when the general Moonraker webcam list is empty. A slicer window is unnecessary for this direct connection.", "brand", [relatedDiscovery,relatedHelp]),
  studio:steps("Use the Bambu Studio window.", "Windows only. This option worked with a P2S in our hardware check. Other models depend on Studio’s layout and video support.", "studio", [
    "In *Bambu Studio → Device → Status*, select the correct printer. Start the camera and check that the picture updates.",
    "In PrintCam, use *Add printer*, choose the exact Bambu model and select *Slicer window* under Connection.",
    "Pick the open Studio window. If necessary, choose *Refresh windows* or *Adjust areas*. Select *Connect*."
  ],windowNote,"bambu",[["bambu-lan","Try direct LAN"],["frozen","Check a frozen view"]]),
  "bambu-lan":steps("Try direct Bambu LAN.", "A direct connection needs a compatible local service. We verified discovery for the P2S and A1 mini. Their direct camera and status connections still need hardware tests.", "bambu", [
    "Look in *Discovery*. Select a detected printer or choose the specific model in *Add printer*. Verify that both the model and address match your printer.",
    "Choose *Bambu LAN* where available, or *Bambu status* for an applicable status-only model. Use the printer’s local access code. The app remembers its certificate on first connection.",
    check
  ],"Some models offer status only or a lower frame rate. Use the code from the printer. Keep access protections enabled.", "bambu", [["studio","Bambu Studio on Windows"],relatedCamera]),
  "slicer-next":steps("Keep Anycubic Cloud.", "Windows only. This is the starting point for a Kobra X that still uses its usual cloud setup.", "anycubic", [
    "In *Anycubic Slicer Next → Workbench → Cloud Printer*, select your printer. Play the camera and check that its picture updates.",
    "In PrintCam, open *Add printer*, choose your model and select *Slicer window*. Pick the open Slicer Next window.",
    "Use *Adjust areas* if the picture or temperature panel is cropped, then choose *Connect*."
  ],windowNote,"anycubic",[["frozen","Check a frozen view"],relatedCamera]),
  "anycubic-lan":steps("Check an existing Anycubic LAN setup.", "Use this experimental route only if LAN Mode is already on. We have verified a Kobra X through Slicer Next on Windows, with cloud mode unchanged.", "discovery", [
    "Open *Discovery* and check the printer’s announcement. Confirm its model and local address.",
    "If its profile offers *Anycubic LAN*, select it. Check the preview and status separately before connecting.",
    "If no local service is available, a separate local camera can still provide a picture."
  ],"Switching a Kobra X to LAN Mode disconnects Anycubic Cloud and remote mobile control. The app leaves that setting alone.", "anycubic", [["slicer-next","Use the cloud view on Windows"],relatedCamera]),
  creality:steps("Check Creality LAN.", "Start with the model and service the printer already provides. Camera availability varies by firmware.", "models", [
    "Look in *Discovery* or choose *Add printer* and select the specific model.",
    "For an existing Creality local service, use *Creality LAN*. With *Connect by IP*, select *Creality LAN printer*. Use the known local address.",
    check
  ],"A printer with an accessible Moonraker server can use the Klipper route instead. A working status connection does not guarantee a video stream.", "brand", [["moonraker","Use Moonraker"],relatedCamera]),
  flashforge:steps("Check Flashforge LAN.", "Some Flashforge printers announce a local camera before they provide job data.", "discovery", [
    "Check *Discovery* for an announced printer. Otherwise use *Add printer* and select the exact model.",
    "For *Flashforge LAN*, confirm the local address. Check the serial number against the machine before using it. Status also needs a check code.",
    "Run the connection check. If only the camera works, review the status access information in the desktop app."
  ],"Keep the serial number, check code and camera address private. A camera may work independently of the status service.", "brand", [relatedHelp,relatedCamera]),
  sdcp:steps("Try SDCP 3.", "Use this option if the printer announces SDCP 3 or you know it already supports that service.", "discovery", [
    "Review the printer in *Discovery*. Confirm the printer model and local address.",
    "To add a known service manually, choose *Add printer → Connect by IP → SDCP 3 printer* and enter the address.",
    check
  ],"Progress needs status broadcasts. The camera needs an available MJPEG stream. PrintCam leaves camera settings unchanged.", "brand", [relatedCamera,relatedHelp]),
  ultimaker:steps("Check an UltiMaker service.", "Use a printer offering the standalone local API. Video support depends on its existing firmware and camera.", "discovery", [
    "Open *Discovery* and select the announced printer. If missing, open *Add printer* and search for *UltiMaker* and select your model.",
    "Select *UltiMaker LAN* and enter the confirmed local address.",
    check
  ],"A cloud dashboard alone cannot supply this service. If only job data is available, a separate local camera can provide a picture.", "brand", [relatedCamera,relatedHelp]),
  cloud:steps("Check for a local option.", "A picture in a mobile app may come through a private cloud service. It may have no local video address.", "models", [
    "Check *Discovery* on the same local network. If nothing appears, look for a supported model under *Add printer*.",
    "If you already view the printer in Bambu Studio or Anycubic Slicer Next on Windows, try *Slicer window* where available.",
    "Otherwise, use an existing compatible local camera or print server. Keep your current account and network settings."
  ],"PrintCam cannot sign into a vendor cloud account or mirror your phone. Never paste an account password or cloud link into a camera URL.", "brand", [["studio","Bambu Studio"],["slicer-next","Anycubic Slicer Next"],relatedCamera]),

  video:steps("Check the camera separately.", "A current progress report means the print service is replying. The video may use another address or service.", "details", [
    "Open *Printer details* on the affected tile. Compare the last image time with the last status update.",
    "If the service has several webcams, select *Camera angle* and try the correct view. A manually entered camera URL overrides automatic selection.",
    "In *Settings*, check the camera URL or remove an old manual override. Use *Check* again. Keep the existing printer information."
  ],"If only a slicer can show the picture, check the selected tab and view there. You can also use an independent camera.", "problem", [relatedCamera,["frozen","Help with a slicer window"]]),
  progress:steps("Check the print service.", "A working picture only proves that a camera or window is visible.", "details", [
    "Open *Printer details* to check the latest print report. A *Network camera* alone has no job data.",
    "For a printer tile, verify the local service, port and access method in *Settings*. Confirm that the account or key has read access.",
    "Choose *Check*. If you have a separate camera, use a printer connection and add the private camera URL to that tile."
  ],"A slicer window shows part of another app. It cannot provide the same structured job data as a direct print service.", "problem", [["browser","Choose a print service"],["usb","Marlin and USB setups"]]),
  frozen:steps("Check which view is updating.", "A still scene can produce identical images. A stale connection means fresh frames stopped arriving.", "details", [
    "For a direct feed, open *Printer details*. Compare the last image time with the actual printer. Check the selected *Camera angle*.",
    "For a slicer window, return to its Device or Workbench tab. Confirm the right printer is selected, restart video there and leave that tab visible.",
    "If the crop is wrong, review *Adjust areas*. Avoid changing printer modes just to refresh a picture."
  ],"A mirrored window cannot reliably tell whether video has stopped. If you have any doubt about the print, check it in person.", "problem", [["studio","Bambu Studio"],["slicer-next","Anycubic Slicer Next"]]),
  pairing:steps("Verify the printer first.", "The app asks for confirmation if the printer needs access or appears at a new address.", "discovery", [
    "In *Discovery*, compare the printer model and local address with the actual machine or its trusted local interface.",
    "For a recognised address change, open the printer’s *Settings* and review the suggested address.",
    "Use the appropriate local access method for that machine. If a certificate or identity changed unexpectedly, stop and check the device before reconnecting."
  ],"Do not post pairing codes, serial numbers or local URLs in a public issue. Review any copied diagnostics before sharing.", "problem", [relatedDiscovery,["brand","Choose the manufacturer"]]),
  layers:steps("Match the print to the slice.", "A live camera alone cannot tell the viewer which G-code layer is printing.", "layers", [
    "Open a matching sliced file using *G-code*. For a multi-plate 3MF, choose the correct plate.",
    "For compatible local servers, try *Printer details → Load G-code*. Verify that the selected file and active job match.",
    "If available, enable *Follow*. Moving the slider or starting playback releases live follow. A tilde marks an estimate."
  ],"An unsliced design file has no toolpath. Use Demo layers to try following a simulated print without uploading a file.", "problem", [["demo","Try the offline demo"],["progress","Check job status"]])
};

const screens = {
  discovery:["setup-discovery", "Discovery with three example printers and separate camera and setup states"],
  ip:["setup-ip", "Connect by IP with the Klipper / Moonraker option selected"],
  models:["setup-models","Add a printer with model search, Connect by IP and Find a profile"],
  camera:["setup-camera","Network camera with an example private stream URL"],
  octo:["setup-octo","OctoPrint settings with an optional API key and camera options"],
  prusa:["setup-prusa","PrusaLink login and separate camera fields"],
  snap:["setup-snap","Snapmaker U1 connection using Snapmaker LAN"],
  bambu:["setup-bambu","Bambu Lab P2S connection with an empty LAN access code field"],
  studio:["setup-studio","Bambu Lab P2S with Slicer window selected on Windows"],
  anycubic:["setup-anycubic","Anycubic Kobra X with Slicer window selected on Windows"],
  "preview-0":["preview-0","Offline demo with four simulated printer views"],
  details:["details","Printer details with separate camera and job checks"],
  layers:["layers","Layer viewer with the simulated gear print"]
};
const base = "https://postmanpat-303.github.io/printcam-station/connect.html";
const get = id => document.getElementById(id);
const make = (tag, text, cls="") => {
  const item = document.createElement(tag);
  item.textContent = text;
  if (cls) item.className = cls;
  return item;
};
function option([key, label, summary], index) {
  const item = make("a", "", "choice");
  item.href = "#"+key;
  const number = make("span", String(index+1).padStart(2, "0"), "num");
  const arrow = make("span", "→", "forward");
  number.setAttribute("aria-hidden", "true");
  arrow.setAttribute("aria-hidden", "true");
  const words = make("span", "");
  words.append(make("b", label), make("small", summary));
  item.append(number, words, arrow);
  return item;
}
function instruction(text) {
  const line = make("li", "");
  text.split("*").forEach((value,i) => line.append(i % 2 ? make("strong", value) : value));
  return line;
}
function more([key, label]) {
  const link = make("a", label + " →");
  link.href = "#"+key;
  return link;
}
function current() {
  const key = location.hash.slice(1);
  return Object.hasOwn(routes, key) ? key : "start";
}
const zoom = get("lightbox");
function render(changed=false) {
  const key = current();
  const page = routes[key];
  const result = !!page.image;
  if (zoom.open) zoom.close();
  document.title = page.title+" · PrintCam Station";
  get("question").textContent = page.title;
  get("description").textContent = page.intro;
  get("step").className = result ? "result-page" : "";
  get("choices").replaceChildren(...(page.options || []).map(option));
  get("instructions").hidden = !result;
  get("instructions").replaceChildren(...(page.items || []).map(instruction));
  get("example").hidden = !result;
  get("related").hidden = !page.related?.length;
  get("related").replaceChildren(...(page.related || []).map(more));
  get("tools").hidden = key === "start";
  get("restart").hidden = page.parent === "start";
  get("print").hidden = !result;
  get("copy-link").hidden = !result;
  get("note").hidden = !page.note;
  get("note").textContent = page.note || "";
  get("feedback").textContent = "";
  get("up").href = "#"+page.parent;
  get("up").textContent = page.parent === "start" ? "← Start over" : "← More options";
  if (result) {
    const [file, alt] = screens[page.image];
    get("screen").src = globalThis.embeddedExamples?.[file] || file+".jpg";
    get("screen").alt = alt;
    get("caption").textContent = "Example screen · Select to enlarge";
    get("inspect").setAttribute("aria-label", "Enlarge example. "+alt);
  }
  if (changed) {
    window.scrollTo({top:0, behavior:"instant"});
    get("question").focus({preventScroll:true});
  }
}
get("inspect").addEventListener("click", () => {
  get("large").src = get("screen").src;
  get("large").alt = get("screen").alt;
  zoom.showModal();
});
get("close").addEventListener("click", () => zoom.close());
zoom.addEventListener("click", e => { if (e.target === zoom) zoom.close(); });
get("print").addEventListener("click", () => window.print());
get("copy-link").addEventListener("click", async () => {
  const key = current();
  const url = base+"#"+key;
  let message;
  try {
    await navigator.clipboard.writeText(url);
    message = "Copied the public link to these steps.";
  } catch {
    message = "Copy this public link · "+url;
  }
  if (key === current()) get("feedback").textContent = message;
});
document.querySelector(".skip").addEventListener("click", e => {
  e.preventDefault();
  get("question").focus();
});
window.addEventListener("hashchange", () => render(true));
render();
