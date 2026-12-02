// A pretend controller for opening the page in a browser (design work, screenshots).
// URL options: ?theme=dark&role=engineer&page=log&results=40&state=offline

import data from "./demo-init.json";

type Emit = (events: unknown[]) => void;
type Message = Record<string, unknown>;

export function createDemo(emit: Emit, params: URLSearchParams) {
  const init = structuredClone(data.init) as Message;
  const prefs = init.preferences as Message;
  if (params.get("theme")) prefs.theme = params.get("theme");
  if (params.get("motion")) prefs.ui_motion = params.get("motion") !== "off";
  if (params.get("margin")) prefs.ui_margin = params.get("margin");
  const state = (values: Message) => emit([{ event: "state", values }]);
  let role = params.get("role") ?? "";
  let count = 4210;
  let screws = 8;
  let barcode = "";
  let confirmId = 0;
  let pending: (() => void) | null = null;
  let ok = 0, ng = 0, okall = 0;

  emit([init, { event: "state", values: { ...data.state, role, link: { status: "searching", text: "Connecting to LAN…" } } }]);

  const online = () => {
    state({
      link: { status: "online", text: "Connected · 192.168.1.50:4001" },
      unit: "lbf.in  ·  controller setting", setpoint: "2.66  ·  lbf.in  ·  HI 3.47  ·  LO 1.74  ·  P1 step 1",
      "torque/Unit": "lbf.in", program: "01", device_id: "001", jobseq: "01 / 01",
      tool_limits: "RPM 200–1000      Torque 0.43–4.34 lbf.in      Tool 0", "device/Device SN": "C00Z-E00001",
      "device/Tool SN": "T00VE00001", "device/Device ID": "001", "device/Firmware": "2.010",
      "device/Tool Firmware": "1.005", "device/Operation Mode": "ADV", "device/Tool Connected": "Yes",
      "device/Tool Enabled": "Enabled", "device/Torque Unit": "lbf.in", "device/Device Type": "TCG",
      "device/Job": "01", "device/Sequence": "01", "device/Program Unit": "01", "device/Tool Stop Status": "None",
      "controller/note": "", "step/unit_note": "Torque values below are in lbf.in",
    });
  };

  const tighten = (quiet = false) => {
    const fail = Math.random() < 0.14;
    const torque = fail ? 0.6 + Math.random() * 0.8 : 2.55 + Math.random() * 0.25;
    const time = 0.35 + Math.random() * 0.12;
    const curve: [number, number][] = [];
    for (let i = 1; i <= 24; i++) curve.push([+(time * i / 24).toFixed(3), +(torque * Math.pow(i / 24, 2.6)).toFixed(3)]);
    if (!fail) screws--;
    const status = fail ? "NG-F" : screws === 0 ? "OKALL" : "OK";
    count++;
    if (status === "OKALL") { okall++; ok++; } else if (status === "OK") ok++; else ng++;
    const now = new Date();
    const pad = (n: number) => String(n).padStart(2, "0");
    const clock = `${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
    const screw = `${pad(screws)}/08`;
    const row = [count - 4210, `2026/12/02 ${clock}`, String(count).padStart(10, "0"), "T00VE00001",
      time.toFixed(4).padStart(9, "0"), torque.toFixed(4).padStart(9, "0"), "lbf.in", "0013.6", status, screw,
      "DEC", barcode, "01", "01", "01"];
    const events: unknown[] = [
      { event: "curve", points: curve },
      { event: "result", row },
      { event: "state", values: {
        verdict: status, counts: { OK: ok, NG: ng, OKALL: okall },
        verdict_detail: `${torque.toFixed(3)} lbf.in  ·  ${time.toFixed(3)} s  ·  screw ${screw}  ·  ${clock}`,
        torque: `${torque.toFixed(4)}  ·  lbf.in`, time: `${time.toFixed(3)}  ·  seconds`,
        thread: "13.6  ·  turns", screw: `${screws} / 8  ·  remaining`,
        "device/Screw Count": screw,
      } },
    ];
    if (status === "OKALL") {
      if (barcode) events.push({ event: "state", values: { barcode: "", part_file: "", scan_note: `${barcode} complete · scan the next part` } });
      barcode = "";
      screws = 8;
    }
    if (quiet) emit(events);
    else {
      // stream the curve first, like the controller does
      emit([{ event: "curve", points: curve.slice(0, 8) }]);
      setTimeout(() => emit([{ event: "curve", points: curve.slice(0, 16) }]), 160);
      setTimeout(() => emit(events), 320);
    }
  };

  if (params.get("state") !== "offline") {
    setTimeout(() => {
      online();
      for (let i = 0; i < Number(params.get("results") ?? 6); i++) tighten(true);
      if (params.get("still") === null) setInterval(() => tighten(), 3600);
    }, params.get("still") !== null ? 0 : 900);
  } else {
    state({ link: { status: "error", text: "192.168.1.50:4001 · No KL-TCG reply." } });
  }

  const notice = (title: string, text: string, level = "success") => emit([{ event: "notice", title, text, level }]);

  return {
    request(msg: Message) {
      switch (msg.action) {
        case "sign_in":
          if ((msg.role === "operator" && msg.password === "1234") || (msg.role === "engineer" && msg.password === "admin")) {
            role = String(msg.role);
            state({ role });
          } else notice("Sign-in failed", "Invalid role or password.", "error");
          break;
        case "sign_out":
          role = "";
          state({ role });
          break;
        case "scan": {
          const code = String(msg.code).trim().toUpperCase();
          if (code.length !== 11) notice("Action failed", `Barcode needs 11 characters. Received ${code.length}.`, "error");
          else if (!code.startsWith("FIC")) notice("Action failed", "Barcode must start with FIC.", "error");
          else {
            barcode = code;
            state({ barcode: code, part_file: `${code}.xml`, scan_note: `Active part · ${code}` });
          }
          break;
        }
        case "reset":
          ok = ng = okall = 0;
          state({ counts: { OK: 0, NG: 0, OKALL: 0 } });
          break;
        case "clear_curve":
          emit([{ event: "curve", points: [] }]);
          break;
        case "clear_results":
          emit([{ event: "clear_results" }]);
          break;
        case "list_ports":
          emit([{ event: "ports", ports: ["COM3", "COM6"] }]);
          break;
        case "read":
          state({ [`${msg.form}/note`]: "Loaded from controller. Change what you need, then Write." });
          if (msg.form === "torque") state({ "torque/Set Torque": "2.66", "torque/HI Torque": "3.47", "torque/LO Torque": "1.74", "torque/RPM": "980", "torque/target": "Program 1  ·  Step 1  (the step running now)", "torque/note": "Loaded from the controller. Change what you need, then Write." });
          break;
        case "write":
        case "console": {
          confirmId++;
          pending = () => notice("Controller acknowledged", "ANS121");
          emit([{ event: "confirm", id: confirmId, title: "Write to controller", text: "Send these parameters to the controller?\n\n{CMD121,2026,12,02,10,30,00,2080,7518,1,1,Step1_,980,2,0.000,999.9,3.06,1,0.8,999.9,0.0,4.00,2.00,10,10,0,0,0,1,}" }]);
          break;
        }
        case "confirm":
          if (msg.accept && pending) pending();
          pending = null;
          break;
        case "appearance":
          state({ theme: msg.theme });
          break;
        case "preferences":
          notice("Preferences saved", "");
          break;
        case "password":
          notice("Password updated", "");
          break;
        case "connect":
          state({ link: { status: "searching", text: "Connecting to LAN…" } });
          setTimeout(online, 900);
          break;
        case "disconnect":
          state({ link: { status: "off", text: "Disconnected" } });
          break;
        case "export_csv":
        case "export_xml":
          notice("Export complete", String(msg.path));
          break;
      }
    },
    host(msg: Message): Message {
      if (msg.host === "pick_save") return { path: `C:\\Station\\Exports\\${msg.name}.${msg.ext}` };
      if (msg.host === "pick_folder") return { path: "C:\\Station\\XMLFiles" };
      return { cancelled: true };
    },
  };
}
