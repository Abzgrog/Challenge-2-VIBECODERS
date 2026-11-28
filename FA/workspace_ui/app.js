"use strict";

const $ = (id) => document.getElementById(id);
const html = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
})[char]);
const count = (length, singular, plural = singular + "s") => length + " " + (length === 1 ? singular : plural);
const human = (value) => String(value ?? "").replaceAll("_", " ");
const percent = (value) => value == null ? "—" : new Intl.NumberFormat("en", {
  style: "percent", maximumFractionDigits: 1,
}).format(value);
const state = {rows: [], templates: [], diagnosis: null, forecast: null, confirmation: "", filePage: 0, editing: -1, busy: false, revision: 0};
const names = {incident: "Incident", investigation: "Investigation", verdict: "Verdict", forecast: "Failure forecast", data: "Data workspace"};
const groups = [
  ["Production output", ["quality", "production_stop"]],
  ["Shift log", ["staffing", "setup_check", "training_pause", "break_end"]],
  ["Equipment log", ["cycle_change", "setting_change", "process_check", "runtime", "maintenance", "restart", "sensor"]],
  ["Material lots", ["material_use", "storage_assignment", "lab_test"]],
  ["Shop environment", ["ambient", "resource_alarm"]],
];
const codes = {
  trainee: ["trainee", "training", "new worker", "new employee", "нович", "стаж"],
  lot_change: ["supplier", "new lot", "material lot", "batch", "партия", "поставщик"],
  shared_resource: ["pressure", "compressor", "compressed air", "давлен", "компресс"],
  restart_setup: ["restart", "setup", "перезапуск"],
  maintenance_change: ["maintenance", "repair", "ремонт"],
  parameter_change: ["setting", "parameter", "настройк"],
  storage_exposure: ["moist", "humid", "warehouse", "влаж", "склад"],
  overload: ["wear", "overload", "runtime", "износ", "нагруз"],
};
const labels = {
  trainee:"Training-related disruption", lot_change:"Material lot change", shared_resource:"Shared resource",
  restart_setup:"Setup after restart", maintenance_change:"Recent maintenance", parameter_change:"Setting change",
  storage_exposure:"Storage conditions", overload:"Load accumulation",
};
const pageSize = 12;
const empty = (message) => '<p class="card empty">' + html(message) + "</p>";
const pill = (text, tone = "neutral") => '<span class="pill ' + tone + '">' + html(text) + "</span>";
const fmtDate = new Intl.DateTimeFormat("en-GB", {day:"numeric", month:"short", timeZone:"UTC"});

function form(id) { return Object.fromEntries(new FormData($(id))); }
function message(text, error = false) {
  const element = $("feedback");
  element.hidden = !text;
  element.textContent = text;
  element.classList.toggle("error", error);
  element.setAttribute("role", error ? "alert" : "status");
  if (text && error) element.scrollIntoView({block:"nearest"});
}
async function api(path, payload) {
  let response;
  try {
    response = await fetch("/api/" + path, payload ? {
      method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(payload),
    } : undefined);
  } catch {
    throw new Error("Cannot reach the local workspace server. Check that it is still running.");
  }
  let result = null;
  try { result = await response.json(); } catch { /* non-JSON body handled below */ }
  if (!response.ok || !result) throw new Error(result?.error || "The operation failed (HTTP " + response.status + ").");
  return result;
}
async function work(button, operation, busyLabel) {
  if (state.busy) return;
  state.busy = true;
  const original = button?.innerHTML;
  if (button) {
    button.disabled = true;
    button.setAttribute("aria-busy", "true");
    if (busyLabel) button.textContent = busyLabel;
  }
  document.body.style.cursor = "progress";
  try {
    message("");
    await operation();
  } catch (error) {
    message(error?.message || String(error), true);
  } finally {
    state.busy = false;
    document.body.style.cursor = "";
    if (button) {
      button.disabled = false;
      button.removeAttribute("aria-busy");
      if (busyLabel) button.innerHTML = original;
    }
  }
}
function show(name, focus = true) {
  for (const view of document.querySelectorAll(".view")) view.hidden = view.id !== name;
  for (const item of document.querySelectorAll("[data-page]")) {
    const here = item.dataset.page === name;
    if (here) item.setAttribute("aria-current", ["incident", "investigation", "verdict"].includes(name) ? "step" : "page");
    else item.removeAttribute("aria-current");
    const marker = item.querySelector(".step");
    if (marker) {
      const done = state.diagnosis && item.dataset.page !== "verdict" && !here;
      marker.classList.toggle("done", Boolean(done));
    }
  }
  $("crumb").textContent = names[name];
  if (name === "incident") renderIncident();
  if (name === "data") renderData();
  if (focus) { $(name + "-title").setAttribute("tabindex", "-1"); $(name + "-title").focus(); window.scrollTo(0, 0); }
}
function invalidate() {
  state.revision++;
  state.diagnosis = null;
  state.forecast = null;
  renderDiagnosis(null);
  renderForecast(null);
}
function setConfirmReady(ready) {
  // Highlight Confirm while a catalog entry is selected but not yet confirmed.
  $("confirm").disabled = !ready;
  $("confirm").classList.toggle("primary", ready);
  $("confirm").classList.toggle("secondary", !ready);
}
function resetMapping() {
  state.confirmation = "";
  $("mapping").value = "";
  setConfirmReady(false);
  $("map-state").textContent = "";
}
function confirmMapping(auto = false) {
  state.revision++;
  state.confirmation = $("mapping").value;
  $("map-state").textContent = (auto ? "Auto-confirmed: " : "Confirmed: ") + $("mapping").selectedOptions[0].text;
  setConfirmReady(false);
  state.diagnosis = null;
  renderDiagnosis(null);
}
function renderIncident() {
  const incident = form("incident-form");
  const cutoff = Date.parse(incident.at);
  const considered = state.rows.filter((row) => Date.parse(row.at) <= cutoff &&
    (!row.line || !incident.line || row.line === incident.line) &&
    (!row.product || !incident.product || row.product === incident.product) &&
    !row.episode);
  let connected = 0;
  $("source-list").innerHTML = groups.map(([name, kinds]) => {
    const matching = considered.filter((row) => kinds.includes(row.kind));
    const ratings = matching.map((row) => row.reliability === "" || row.reliability == null ? 1 : Number(row.reliability))
      .filter((value) => Number.isFinite(value) && value >= 0 && value <= 1);
    if (matching.length) connected++;
    const metric = ratings.length ? "Reliability " + (ratings.reduce((a,b) => a+b, 0)/ratings.length).toFixed(2) : "No reliability estimate";
    return "<li><div><strong>" + html(name) + "</strong><small>" + (matching.length ? html(metric) : "No records in scope") +
      "</small></div>" + (matching.length ? pill("Available","good") : pill("Missing","warning")) + "</li>";
  }).join("");
  $("source-count").textContent = connected + " of " + groups.length + " source groups available in scope";
  $("incident-footer").textContent = count(state.templates.length, "catalog template") + " · Missing evidence is flagged.";
  $("side-case").textContent = incident.line ? [incident.line, incident.product].filter(Boolean).join(" · ") : "No line selected";
  const points = quality(incident).filter((point) => point.line === incident.line);
  const latest = points.at(-1);
  $("defect-rate").textContent = latest ? percent(latest.value / 100) : "—";
  $("metric-label").textContent = latest ? "Defect rate on " + incident.line : "No defect-rate measurement in scope";
  $("baseline").textContent = points.length > 1 ? percent(points.slice(0,-1).reduce((sum,point) => sum + point.value,0)
    / (100 * (points.length - 1))) + " average in earlier records" : "";
}
function quality(incident) {
  const cutoff = Date.parse(incident.at);
  return state.rows.flatMap((row) => {
    const time = Date.parse(row.at);
    if (row.kind !== "quality" || !row.line || !(time <= cutoff) || (incident.product && row.product !== incident.product)) return [];
    const value = Number(row.produced) > 0 && row.scrap != null && row.scrap !== "" ? 100 * Number(row.scrap) / Number(row.produced)
      : row.value !== "" && row.value != null ? Number(row.value) : NaN;
    return Number.isFinite(value) && value >= 0 && value <= 100 ? [{time,value,line:row.line}] : [];
  }).sort((a,b) => a.time - b.time);
}
function chart(incident, change) {
  const points = quality(incident);
  if (!points.length) return '<div class="plot empty">No defect-rate records are available for this scope.</div>';
  const byLine = new Map();
  for (const point of points) {
    if (!byLine.has(point.line)) byLine.set(point.line, []);
    byLine.get(point.line).push(point);
  }
  const palette = ["#596d64","#7b8170","#557789","#735583"];
  const series = [...byLine].sort(([a],[b]) => Number(a === incident.line) - Number(b === incident.line))
    .map(([line, data], i) => ({line, data, color:line === incident.line ? "#a3492e" : palette[i % palette.length]}));
  const first = points[0].time, last = points.at(-1).time;
  const left = 44, right = 608, top = 25, bottom = 151;
  const highest = Math.max(4, Math.ceil(points.reduce((maximum, point) => Math.max(maximum, point.value), 0) / 4) * 4);
  const x = (time) => left + (time-first)/(last-first || 1)*(right-left);
  const y = (value) => bottom - value / highest * (bottom-top);
  let graph = "";
  for (const fraction of [0,.25,.5,.75,1]) {
    const pos = y(highest * fraction);
    graph += '<path class="gridline" d="M'+left+" "+pos+"H"+right+'"/><text x="32" y="'+(pos+4)+'" text-anchor="end">'+highest*fraction+"%</text>";
  }
  if (change && change.at) {
    const at = Date.parse(change.at);
    if (at >= first && at <= last) graph += '<path stroke="#5d735e" stroke-dasharray="4 4" d="M'+x(at)+" "+top+"V"+bottom+'"/>'
      + '<text x="'+Math.min(x(at)+6,right-100)+'" y="15">Lot '+html(change.fields?.lot || "change")+"</text>";
  }
  for (const {line,data,color} of series) {
    const end = data.at(-1);
    graph += '<polyline fill="none" stroke="'+color+'" stroke-width="'+(line === incident.line ? 3 : 1.7)
      + '" stroke-linejoin="round" stroke-linecap="round" points="'+data.map(p=>x(p.time)+","+y(p.value)).join(" ")+'"/>'
      + '<circle cx="'+x(end.time)+'" cy="'+y(end.value)+'" r="3" fill="'+color+'"/>';
  }
  graph += '<text x="'+left+'" y="174">'+fmtDate.format(first)+'</text><text x="'+right+'" y="174" text-anchor="end">'+fmtDate.format(last)+"</text>";
  return '<div class="plot"><div class="legend">'+series.map(({line,color})=>'<span style="--series:'+color+'">'+html(line)+"</span>").join("")
    +'</div><svg class="chart" viewBox="0 0 630 182" role="img" aria-label="Defect rate over time by production line">'+graph+"</svg></div>";
}
function renderDiagnosis(bundle) {
  $("export").disabled = !bundle;
  if (!bundle) {
    $("investigation-caption").textContent = "Compare the evidence across possible causes.";
    $("investigation-body").innerHTML = empty("Run an investigation from the Incident screen to see candidate causes.");
    $("verdict-body").innerHTML = empty("The verdict and evidence will appear after an investigation.");
    return;
  }
  const {result, incident} = bundle;
  const active = result.top_causes ?? [], rejected = result.rejected ?? [];
  $("investigation-caption").textContent = count(result.candidate_count ?? active.length + rejected.length, "cause") + " tested against the available data";
  const missing = (cause) => !cause.coverage || !cause.evidence_score || cause.evidence_score < 0 || (cause.conditions ?? []).some(c => c.status === "unknown");
  const columns = [[rejected, "Ruled out", "bad"], [active.filter(missing),"Insufficient data","warning"],
    [active.filter(cause => !missing(cause)), "Candidates","good"]];
  const starting = result.starting_hypothesis;
  const startCondition = starting?.candidates?.[0]?.conditions?.find(item => item.status === "refuted");
  const start = starting ? '<div class="strip"><strong>'+html(hypothesisLabel(starting.id))+
    '</strong>'+pill(starting.status === "refuted" ? "Ruled out" : human(starting.status), starting.status === "refuted" ? "bad" : "neutral")+
    (startCondition ? "<p>"+html(startCondition.evidence ? observed(startCondition.evidence) : startCondition.condition)+"</p>" : "")+"</div>" : "";
  const lead = active[0];
  const cross = lead?.evidence?.find(item => item.model === "cross_link");
  const lot = cross?.events?.find(event => event.kind === "material_use");
  $("investigation-body").innerHTML = start + '<div class="board">'+columns.map(([causes,title,tone])=>'<section><div class="column-head"><h2>'
    +pill(title,tone)+'</h2><strong>'+causes.length+'</strong></div>'+causes.map(cause=>{
      const condition = (cause.conditions ?? []).find(item=>item.status === "refuted" || item.status === "unknown");
      const summary = condition?.condition || (missing(cause) ? "Current evidence does not cover the declared symptoms." : "Explains " + percent(cause.coverage) + " of symptom weight.");
      const detail = cause.evidence?.slice(0,5).map(item=>html(item.description)).join("<br>");
      return '<article class="cause"><strong>'+html(cause.label)+"</strong><p>"+html(summary)+"</p>"+
        (detail ? "<details><summary>Evidence</summary><p>"+detail+"</p></details>" : "")+"</article>";
    }).join("")+(causes.length ? "" : '<p class="empty">None</p>')+"</section>").join("")+
    '</div><section class="card split cross-layout"><div class="cross-copy"><h2>Cross-link</h2><p class="muted">'+
    html(cross?.description || "No cross-source link supports the leading cause.")+
    '</p><button class="primary" type="button" data-go="verdict">See verdict <span aria-hidden="true">→</span></button></div><div><h3>Defect rate by line</h3>'+
    chart(incident,lot)+"</div></section>";
  renderVerdict(bundle, 0);
}
function hypothesisLabel(id) {
  const [base, ...rest] = String(id ?? "").split(":");
  return (labels[base] || human(base)) + (rest.length ? " · " + rest.join(":") : "");
}
function observed(event) {
  const fields = event.fields || {};
  if (event.kind === "staffing" && fields.trainees != null) return count(fields.trainees,"trainee");
  if (event.kind === "material_use") return [fields.lot, fields.line].filter(Boolean).join(" → ");
  if (event.kind === "quality" && fields.value != null) return percent(Number(fields.value)/100) + " scrap" + (fields.line ? " · " + fields.line : "");
  if (fields.value != null) return fields.value + " · " + human(fields.metric || event.kind);
  return human(event.kind);
}
function renderVerdict(bundle, selected) {
  const {result, incident} = bundle;
  const top = (result.top_causes ?? []).slice(0,4), cause = top[selected], lead = top[0], key = result.key_evidence;
  const change = lead?.evidence?.flatMap(item=>item.events ?? []).find(item=>item.kind === "material_use");
  const supported = result.status === "supported";
  const starting = result.starting_hypothesis?.candidates ?? [];
  const residual = result.unexplained_residual || [];
  const why = result.provisional_reasons || [];
  const facts = (cause?.evidence ?? []).map(item=>{
    const decisive = selected === 0 && (item.events ?? []).some(event=>event.id === key?.removed_event_id);
    return [item.description,item.events ?? [],decisive ? "Key evidence" : item.contribution < 0 ? "Conflicts" : "Supports",
      decisive || item.contribution >= 0 ? "good" : "bad"];
  });
  for (const item of starting.flatMap(item=>item.conditions ?? []).filter(item=>item.status==="refuted"))
    facts.push([item.condition,item.evidence ? [item.evidence] : [],"Rules out guess","bad"]);
  const ranks = top.map((item,index)=>'<li><button type="button" data-rank="'+index+'" aria-pressed="'+(selected===index)+'"><span>'
    +html(item.label)+'</span><strong>'+percent(item.rating_share)+'</strong></button></li>').join("");
  const rows = facts.map(([fact,events,effect,tone])=>'<tr><td>'+html(fact)+"</td><td>"+events.map(event=>html(event.source)+"<small>"+html(event.id)+"</small>").join("")
    +"</td><td>"+events.map(event=>html(observed(event))).join("<br>")+'</td><td><span class="pill effect '+tone+'">'+html(effect)+"</span></td></tr>").join("");
  $("verdict-body").innerHTML = '<div class="split verdict-layout"><section class="card leading">'+pill(supported?"Supported verdict":"Provisional verdict",supported?"good":"warning")
    +"<h2>"+html(lead?.label || "No supported explanation")+"</h2><p class=\"muted\">"+(lead ? percent(lead.coverage)+" of symptom weight explained" : "Review data coverage and rerun the investigation.")
    +'</p>'+(ranks ? '<ul class="rank" aria-label="Ranked causes">'+ranks+'</ul><p class="muted"><small>Percentages show share of ranking score.</small></p>' : "")
    +'</section><section class="card"><h2>Defect rate by line</h2>'+chart(incident,change)+'</section></div>'
    +'<div class="split evidence-layout"><section class="card"><h2>Why this verdict?</h2>'
    +(rows?'<div class="table-scroll"><table class="evidence-table"><thead><tr><th scope="col">Fact</th><th scope="col">Source records</th><th scope="col">Observed</th><th scope="col">Effect</th></tr></thead><tbody>'+rows+'</tbody></table></div>':'<p class="muted">No evidence records for this cause.</p>')
    +'</section><div class="stack">'+note("Key evidence",key ? "Without "+key.removed_event_id+", the verdict becomes "+human(key.verdict_after_removal)+"."+
        (key.leader_changed ? " The leading cause changes." : "") : "No decisive record was identified.","key")
    +note("Next check",cause?.next_check || "Collect more evidence before choosing a check.","")
    +note("Unexplained residual",residual.length ? residual.map(human).join(", ") + "." : "The leading cause covers all declared symptoms.","",
        why.length ? "Provisional because of " + why.map(human).join(", ") + "." : "")
    +"</div></div>";
}
function note(title, text, style, extra="") {
  return '<section class="card note '+style+'"><h2>'+html(title)+"</h2><p>"+html(text)+"</p>"+(extra?"<p>"+html(extra)+"</p>":"")+"</section>";
}
function renderForecast(result) {
  $("export-forecast").disabled = !result;
  if (!result) {
    $("forecast-body").innerHTML = empty("Run a forecast to see historical failure frequency and sensor trends.");
    return;
  }
  $("forecast-body").innerHTML = '<div class="forecasts">'+(result.forecasts ?? []).map(item=>{
    const good = item.status === "no_elevated_risk_detected";
    const chartRow = (name, rate) => '<div class="distribution"><span>'+html(name)+"</span>"+
      (rate == null || !Number.isFinite(Number(rate)) ? "<span>Unavailable</span>" : '<progress aria-label="'+html(name)+'" max="1" value="'+Number(rate)+'"></progress>')+
      "<strong>"+percent(rate)+"</strong></div>";
    const rows = Object.entries(item.sensor_trends || {}).map(([name,sensor])=>"<tr><td>"+html(name)+"</td><td>"+html(sensor.slope_per_hour)+
      "</td><td>"+html(sensor.rise_threshold)+"</td><td>"+pill(sensor.rising ? "Rising" : "Stable",sensor.rising ? "warning" : "neutral")+"</td></tr>").join("");
    return '<div class="split forecast-result"><section class="card"><h2>'+html(human(item.failure_type))+" · "+html(item.horizon_hours)+" h</h2>"+
      pill(human(item.status),good?"good":"warning")+chartRow("Comparable",item.historical_frequency)+chartRow("Baseline",item.baseline_frequency)+
      '<p class="muted">'+count(item.failures_after_comparable_incidents,"failure")+" across "+count(item.comparable_incidents,"comparable episode")+"</p>"+
      (item.frequency_interval_95 ? '<p class="muted"><small>95% frequency interval: '+item.frequency_interval_95.map(percent).join("–")+"</small></p>" : "")+"</section>"+
      '<section class="card"><h2>Sensor trends</h2>'+(rows?'<div class="table-scroll"><table><thead><tr><th>Sensor</th><th>Rate / h</th><th>Threshold</th><th>Pattern</th></tr></thead><tbody>'+rows+'</tbody></table></div>'
      :'<p class="muted">No sensor trend is available for this request.</p>')+"</section></div>";
  }).join("")+"</div>";
}

function renderData() {
  const filter = $("filter").value.trim().toLowerCase();
  const visible = state.rows.map((row,index)=>({row,index}))
    .filter(({row})=>!filter || Object.values(row).some(value=>String(value ?? "").toLowerCase().includes(filter)));
  const lastPage = Math.max(0, Math.ceil(visible.length/pageSize)-1);
  state.filePage = Math.min(state.filePage,lastPage);
  const start = state.filePage * pageSize;
  const rows = visible.slice(start,start+pageSize).map(({row,index})=>"<tr><td><strong>"+html(row.id)+"</strong><small>"+html(row.at)+"</small></td><td>"+
    html(human(row.kind))+"</td><td>"+html(row.source)+"</td><td>"+html([row.line,row.lot || row.asset].filter(Boolean).join(" · ") || "—")+
    '</td><td><button type="button" class="secondary" data-edit="'+index+'" aria-label="Edit '+html(row.id)+'">Edit</button></td></tr>').join("");
  $("data-rows").innerHTML = rows ? '<div class="table-scroll"><table class="data-table"><thead><tr><th scope="col">Event and timestamp</th><th scope="col">Kind</th><th scope="col">Source</th><th scope="col">Line / lot / asset</th><th scope="col">Action</th></tr></thead><tbody>'+
    rows+"</tbody></table></div>" : '<p class="empty">No matching records.</p>';
  $("data-count").textContent = visible.length ? (start+1)+"–"+Math.min(start+pageSize,visible.length)+" of "+count(visible.length,"record") : "0 records";
  $("prev").disabled = state.filePage <= 0;
  $("next").disabled = state.filePage >= lastPage;
}
function editEvent(index) {
  const record = index < 0 ? {} : state.rows[index];
  state.editing = index;
  const primary = ["id","at","kind","source","reliability","line","lot","asset","value"];
  const keys = [...new Set([...primary,...Object.keys(record),...state.rows.flatMap(row=>Object.keys(row))])];
  $("event-title").textContent = index < 0 ? "Add record" : "Edit " + record.id;
  $("event-fields").innerHTML = keys.map(key=>"<label>"+html(human(key))+'<input name="'+html(key)+'" value="'+html(record[key])+'" '+
    (primary.slice(0,4).includes(key) ? "required" : "")+"></label>").join("");
  $("event-error").hidden = true;
  $("remove-event").hidden = index < 0;
  $("event-dialog").showModal();
}
function updateRows(rows, title) {
  state.rows = rows;
  state.filePage = 0;
  if (title) $("dataset").textContent = title;
  $("known-lines").replaceChildren(...[...new Set(rows.map(r=>r.line).filter(Boolean))].sort().map(line=>{
    const option = document.createElement("option");
    option.value = line;
    return option;
  }));
  invalidate();
  renderIncident();
  renderData();
}
function readIncident() {
  const incident = form("incident-form");
  const symptoms = {};
  for (const token of incident.symptoms.split(",").map(s=>s.trim()).filter(Boolean)) {
    const [id, raw = "1", ...extra] = token.split("=").map(s=>s.trim());
    const weight = Number(raw);
    if (!id || extra.length || !Number.isFinite(weight) || weight <= 0)
      throw new Error("Use comma-separated symptom IDs, with positive weights such as high_scrap=2.");
    Object.defineProperty(symptoms,id,{value:weight,enumerable:true,configurable:true});
  }
  if (!Object.keys(symptoms).length) throw new Error("Enter at least one symptom ID.");
  return {line:incident.line.trim(), product:incident.product.trim(), at:incident.at.trim(),
    symptoms, starting_hypothesis:state.confirmation || null};
}
async function loadDemo() {
  const demo = await api("demo");
  state.templates = demo.templates;
  const incident = $("incident-form").elements, forecast = $("forecast-form").elements;
  for (const key of ["line","product","at"]) incident[key].value = demo.incident[key];
  incident.symptoms.value = Object.entries(demo.incident.symptoms).map(([id,value])=>id+"="+value).join(", ");
  for (const key of ["asset","mode","at"]) forecast[key].value = demo.forecast[key];
  $("mapping").innerHTML = '<option value="">Choose from catalog</option>'+state.templates
    .map(id=>'<option value="'+html(id)+'">'+html(labels[id] || human(id))+"</option>").join("");
  $("guess").value = demo.incident.starting_hypothesis === "trainee" ? "I think new trainees made mistakes on Line 3." : "";
  updateRows(demo.events,"Demo dataset");
  if ($("guess").value) mapGuess(); else resetMapping();
}
// Maps the free-text guess to a catalog entry. Returns true when exactly one entry matches.
function mapGuess() {
  const guess = $("guess").value.trim().toLowerCase();
  const hits = state.templates.includes(guess) ? [guess] : state.templates.filter(id=>codes[id]?.some(word=>guess.includes(word)));
  resetMapping();
  if (hits.length !== 1) {
    $("map-state").textContent = !guess ? "Describe a guess or choose a catalog entry."
      : hits.length ? "Several catalog entries match (" + hits.map(id=>labels[id] || human(id)).join(", ") + "). Choose one and confirm it."
      : "No catalog entry matches this guess. Choose one and confirm it, or clear the text.";
    return false;
  }
  $("mapping").value = hits[0];
  $("map-state").textContent = "Suggested match: " + $("mapping").selectedOptions[0].text + ". Confirm to use it.";
  setConfirmReady(true);
  return true;
}
// Before running: resolve an unconfirmed hypothesis when the intent is unambiguous.
function resolveHypothesis() {
  if (state.confirmation) return;
  if ($("mapping").value) return confirmMapping(true);
  if (!$("guess").value.trim()) return;
  if (mapGuess()) return confirmMapping(true);
  $("mapping").focus();
  throw new Error("The starting hypothesis is ambiguous. Choose a catalog entry and confirm it, or clear the text to proceed without one.");
}
function downloadJson(data, filename) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}));
  const file = document.createElement("a");
  file.href = url;
  file.download = filename;
  file.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}

document.addEventListener("click", event=>{
  const target = event.target.closest("button");
  if (!target) return;
  if (target.dataset.page || target.dataset.go) show(target.dataset.page || target.dataset.go);
  if (target.dataset.edit !== undefined) editEvent(Number(target.dataset.edit));
  if (target.dataset.rank !== undefined && state.diagnosis) {
    renderVerdict(state.diagnosis, Number(target.dataset.rank));
    document.querySelector('[data-rank="'+target.dataset.rank+'"]')?.focus({preventScroll:true});
  }
});
$("incident-form").addEventListener("input", ()=>{
  state.revision++;
  if (state.diagnosis) { state.diagnosis = null; renderDiagnosis(null); }
  renderIncident();
});
$("incident-form").addEventListener("submit", event=>{
  event.preventDefault();
  work($("run"), async ()=>{
    if (!state.rows.length) throw new Error("Import records in Data workspace before running an investigation.");
    resolveHypothesis();
    const incident = readIncident();
    const revision = state.revision;
    const result = await api("diagnose",{incident,events:state.rows,top:2147483647});
    if (revision !== state.revision) throw new Error("The input changed while the investigation ran. Run it again for the current data.");
    state.diagnosis = {result,incident};
    renderDiagnosis(state.diagnosis);
    show("investigation");
  }, "Running…");
});
$("incident-form").elements.symptoms.addEventListener("invalid", ()=>$("incident-form").querySelector("details").open = true);
$("guess").addEventListener("input", ()=>{
  if (state.confirmation) { state.revision++; state.diagnosis = null; renderDiagnosis(null); }
  resetMapping();
});
$("interpret").addEventListener("click", mapGuess);
$("mapping").addEventListener("change", ()=>{
  const changed = Boolean(state.confirmation);
  state.confirmation = "";
  setConfirmReady(Boolean($("mapping").value));
  $("map-state").textContent = $("mapping").value ? "Confirm this catalog entry to use it." : "";
  if (changed) { state.revision++; state.diagnosis = null; renderDiagnosis(null); }
});
$("confirm").addEventListener("click", ()=>{ if ($("mapping").value) confirmMapping(); });
$("export").addEventListener("click", ()=>{
  if (state.diagnosis) downloadJson(state.diagnosis.result,"dr-house-verdict.json");
});
$("export-forecast").addEventListener("click", ()=>{
  if (state.forecast) downloadJson(state.forecast,"dr-house-forecast.json");
});
$("forecast-form").addEventListener("input", ()=>{state.revision++;state.forecast=null;renderForecast(null);});
$("forecast-form").addEventListener("submit", event=>{
  event.preventDefault();
  work(event.submitter || $("forecast-form").querySelector("[type=submit]"),async ()=>{
    if (!state.rows.length) throw new Error("Import records in Data workspace before running a forecast.");
    const revision = state.revision;
    const result = await api("forecast",{request:form("forecast-form"),events:state.rows});
    if (revision !== state.revision) throw new Error("The input changed while the forecast ran. Run it again for the current data.");
    state.forecast = result;
    renderForecast(state.forecast);
  }, "Running…");
});
$("demo").addEventListener("click",()=>work($("demo"),async ()=>{await loadDemo();message("Demo records restored.");},"Loading…"));
$("csv").addEventListener("change",event=>{
  const inputs = [...event.target.files];
  event.target.value = "";
  if (inputs.length) work(null,async ()=>{
    const files = await Promise.all(inputs.map(async file=>({name:file.name,text:await file.text()})));
    const result = await api("import",{files});
    updateRows(result.events,"Imported dataset");
    message("Imported " + count(result.events.length,"record") + ".");
  });
});
$("filter").addEventListener("input",()=>{state.filePage=0;renderData();});
$("prev").addEventListener("click",()=>{state.filePage--;renderData();});
$("next").addEventListener("click",()=>{state.filePage++;renderData();});
$("add").addEventListener("click",()=>editEvent(-1));
$("close-event").addEventListener("click",()=>$("event-dialog").close());
$("remove-event").addEventListener("click",()=>{
  if (state.editing < 0) return;
  state.rows.splice(state.editing,1);
  $("event-dialog").close();
  updateRows(state.rows,"Edited dataset");
  message("Record removed. Rerun the analysis to see the impact.");
});
$("event-form").addEventListener("submit",event=>{
  event.preventDefault();
  const record = form("event-form");
  record.id = record.id.trim();
  const rating = record.reliability.trim();
  const validation = !record.id || !record.source.trim() || !record.kind.trim() ? "Enter an ID, event kind and source."
    : state.rows.some((row,i)=>i!==state.editing && row.id===record.id) ? "That record ID already exists."
    : !Number.isFinite(Date.parse(record.at)) || !/(?:Z|[+-]\d\d:\d\d)$/i.test(record.at.trim()) ? "Use a timestamp with a timezone, for example 2026-11-23T10:00:00Z."
    : rating && (!Number.isFinite(Number(rating)) || Number(rating)<0 || Number(rating)>1) ? "Reliability must be between 0 and 1." : "";
  $("event-error").textContent = validation;
  $("event-error").hidden = !validation;
  if (validation) return;
  // Drop blank optional fields so edited rows keep the same shape as imported ones.
  for (const key of Object.keys(record)) if (record[key].trim() === "" && !["id","at","kind","source"].includes(key)) delete record[key];
  if (state.editing < 0) state.rows.push(record); else state.rows[state.editing] = record;
  $("event-dialog").close();
  updateRows(state.rows,"Edited dataset");
  message("Record saved. Rerun the analysis to see the impact.");
});
invalidate();
work(null,async ()=>{
  try { await loadDemo(); }
  catch (error) { $("dataset").textContent = "No data loaded"; throw error; }
});
