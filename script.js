const capacityText = document.querySelector(".sign-capacity").textContent;
const CAPACITY = parseInt(capacityText.replace("/", "").trim(), 10) || 10;
const GAUGE_CIRCUMFERENCE = 2 * Math.PI * 52;

let lastEventType = null;

function formatTime(iso) {
  if (!iso) return null;
  const d = new Date(iso);
  if (isNaN(d.getTime())) return iso;
  return d.toLocaleString("ar-EG", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    day: "2-digit",
    month: "2-digit",
  });
}

async function fetchStatus() {
  try {
    const res = await fetch("/api/status");
    const data = await res.json();
    updateStatusUI(data);
  } catch (err) {
    setConnection(false, "تعذر الاتصال بالخادم");
  }
}

function updateStatusUI(data) {
  const signStatus = document.getElementById("signStatus");
  signStatus.textContent = data.is_full ? "ممتلئ" : "متاح";
  signStatus.classList.toggle("full", data.is_full);

  document.getElementById("countDigits").textContent = String(
    data.current_count
  ).padStart(2, "0");
  document.getElementById("countValue").textContent = data.current_count;
  document.getElementById("occupancyValue").textContent =
    data.occupancy_percent + "%";

  const fill = document.getElementById("gaugeFill");
  const offset =
    GAUGE_CIRCUMFERENCE -
    (data.occupancy_percent / 100) * GAUGE_CIRCUMFERENCE;
  fill.style.strokeDasharray = GAUGE_CIRCUMFERENCE;
  fill.style.strokeDashoffset = offset;
  fill.classList.remove("mid", "high");
  if (data.occupancy_percent >= 90) fill.classList.add("high");
  else if (data.occupancy_percent >= 70) fill.classList.add("mid");

  document.getElementById("lastEntry").textContent =
    formatTime(data.last_entry_time) || "--";
  document.getElementById("lastExit").textContent =
    formatTime(data.last_exit_time) || "--";
  document.getElementById("lastUpdate").textContent =
    formatTime(data.last_update) || "--";

  setConnection(
    data.arduino_connected,
    data.arduino_connected ? "متصل بالأردوينو" : "غير متصل بالأردوينو"
  );
}

function setConnection(online, text) {
  const status = document.getElementById("connStatus");
  status.classList.toggle("online", online);
  status.classList.toggle("offline", !online);
  document.getElementById("connText").textContent = text;
}

async function fetchLogs() {
  try {
    const res = await fetch("/api/logs?limit=30");
    const logs = await res.json();
    renderLogs(logs);
  } catch (err) {
    // The next refresh will try again.
  }
}

function renderLogs(logs) {
  const list = document.getElementById("logList");

  if (!logs.length) {
    list.innerHTML = '<p class="log-empty">لا توجد بيانات حتى الآن</p>';
    return;
  }

  if (logs[0].event_type !== lastEventType) {
    lastEventType = logs[0].event_type;
    animateBarrier(lastEventType);
  }

  list.innerHTML = logs
    .map(
      (log) => `
      <div class="log-row ${log.event_type === "ENTRY" ? "entry" : "exit"}">
        <span class="log-icon">${log.event_type === "ENTRY" ? "د" : "خ"}</span>
        <span class="log-type">${log.event_type === "ENTRY" ? "دخول" : "خروج"}</span>
        <span class="log-time">${formatTime(log.timestamp)}</span>
        <span class="log-count">${log.count_after} / ${CAPACITY}</span>
      </div>`
    )
    .join("");
}

function animateBarrier(eventType) {
  const arm = document.getElementById("barrierArm");
  arm.classList.add("open");
  setTimeout(() => arm.classList.remove("open"), 1400);
}

async function simulate(type) {
  await fetch(`/api/simulate/${type}`, { method: "POST" });
  fetchStatus();
  fetchLogs();
}

fetchStatus();
fetchLogs();

setInterval(fetchStatus, 2000);
setInterval(fetchLogs, 2000);