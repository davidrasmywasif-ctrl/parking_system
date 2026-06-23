import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, render_template, request

try:
    import serial
except ImportError:
    serial = None

# الإعدادات - Configuration
CAPACITY = 6                
SERIAL_PORT = "COM5"   
BAUD_RATE = 9600
DB_PATH = Path(__file__).parent / "garage.db"

app = Flask(__name__)

# قاعدة البيانات - Database
def get_db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_type TEXT NOT NULL,        -- ENTRY / EXIT
            timestamp TEXT NOT NULL,
            count_after INTEGER NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            current_count INTEGER NOT NULL DEFAULT 0,
            last_update TEXT,
            arduino_connected INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.execute(
        "INSERT OR IGNORE INTO state (id, current_count, last_update, arduino_connected) "
        "VALUES (1, 0, ?, 0)",
        (datetime.now().isoformat(timespec="seconds"),),
    )
    conn.commit()
    conn.close()


db_lock = threading.Lock()


def record_event(event_type: str):
    """يسجل دخول/خروج سيارة ويحدّث العداد الحالي (تُستخدم في أزرار المحاكاة /api/simulate)."""
    with db_lock:
        conn = get_db()
        row = conn.execute("SELECT current_count FROM state WHERE id = 1").fetchone()
        count = row["current_count"]

        if event_type == "ENTRY":
            count = min(count + 1, CAPACITY)
        elif event_type == "EXIT":
            count = max(count - 1, 0)

        now = datetime.now().isoformat(timespec="seconds")

        conn.execute(
            "INSERT INTO logs (event_type, timestamp, count_after) VALUES (?, ?, ?)",
            (event_type, now, count),
        )
        conn.execute(
            "UPDATE state SET current_count = ?, last_update = ? WHERE id = 1",
            (count, now),
        )
        conn.commit()
        conn.close()


def handle_slot_update(slots_left: int):

    slots_left = max(0, min(CAPACITY, slots_left))
    new_count = CAPACITY - slots_left

    with db_lock:
        conn = get_db()
        row = conn.execute("SELECT current_count FROM state WHERE id = 1").fetchone()
        prev_count = row["current_count"]

        if new_count == prev_count:
            conn.close()
            return

        event_type = "ENTRY" if new_count > prev_count else "EXIT"
        now = datetime.now().isoformat(timespec="seconds")

        conn.execute(
            "INSERT INTO logs (event_type, timestamp, count_after) VALUES (?, ?, ?)",
            (event_type, now, new_count),
        )
        conn.execute(
            "UPDATE state SET current_count = ?, last_update = ? WHERE id = 1",
            (new_count, now),
        )
        conn.commit()
        conn.close()

    print("دخلت سيارة" if event_type == "ENTRY" else "خرجت سيارة")


def set_arduino_status(connected: bool):
    with db_lock:
        conn = get_db()
        conn.execute(
            "UPDATE state SET arduino_connected = ? WHERE id = 1",
            (1 if connected else 0,),
        )
        conn.commit()
        conn.close()

# قراءة بيانات الأردوينو عبر الكابل (Serial)
def serial_listener():
    """يعمل في Thread منفصل، يقرأ من منفذ الـ USB باستمرار."""
    if serial is None:
        print("⚠️  مكتبة pyserial غير مثبتة. شغّل: pip install pyserial")
        return

    while True:
        try:
            with serial.Serial(SERIAL_PORT, BAUD_RATE, timeout=2) as ser:
                print(f"✅ تم الاتصال بالأردوينو على {SERIAL_PORT}")
                set_arduino_status(True)
                while True:
                    line = ser.readline().decode("utf-8", errors="ignore").strip()
                    if not line:
                        continue
                    if line.startswith("S:"):
                        try:
                            slots_left = int(line[2:].strip())
                        except ValueError:
                            continue
                        handle_slot_update(slots_left)
        except Exception as exc:
            set_arduino_status(False)
            print(f"⚠️  لا يمكن الاتصال بالأردوينو ({SERIAL_PORT}): {exc} — إعادة المحاولة خلال 5 ثوانٍ")
            time.sleep(5)

# المسارات - Routes
@app.route("/")
def index():
    return render_template("index.html", capacity=CAPACITY)


@app.route("/api/status")
def api_status():
    conn = get_db()
    state = conn.execute("SELECT * FROM state WHERE id = 1").fetchone()
    last_entry = conn.execute(
        "SELECT timestamp FROM logs WHERE event_type = 'ENTRY' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    last_exit = conn.execute(
        "SELECT timestamp FROM logs WHERE event_type = 'EXIT' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    conn.close()

    count = state["current_count"]
    occupancy = round((count / CAPACITY) * 100) if CAPACITY else 0

    return jsonify(
        {
            "status": "ممتلئ" if count >= CAPACITY else "متاح",
            "is_full": count >= CAPACITY,
            "current_count": count,
            "capacity": CAPACITY,
            "occupancy_percent": occupancy,
            "last_entry_time": last_entry["timestamp"] if last_entry else None,
            "last_exit_time": last_exit["timestamp"] if last_exit else None,
            "last_update": state["last_update"],
            "arduino_connected": bool(state["arduino_connected"]),
        }
    )


@app.route("/api/logs")
def api_logs():
    limit = request.args.get("limit", default=30, type=int)
    conn = get_db()
    rows = conn.execute(
        "SELECT event_type, timestamp, count_after FROM logs ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route("/api/simulate/<event>", methods=["POST"])
def api_simulate(event):
    """زر تجربة بدون أردوينو فعلي متصل."""
    event = event.upper()
    if event not in ("ENTRY", "EXIT"):
        return jsonify({"error": "invalid event"}), 400
    record_event(event)
    return jsonify({"ok": True})


@app.route("/api/reset", methods=["POST"])
def api_reset():
    with db_lock:
        conn = get_db()
        now = datetime.now().isoformat(timespec="seconds")
        conn.execute(
            "UPDATE state SET current_count = 0, last_update = ? WHERE id = 1", (now,)
        )
        conn.commit()
        conn.close()
    return jsonify({"ok": True})


if __name__ == "__main__":
    init_db()
    threading.Thread(target=serial_listener, daemon=True).start()
    app.run(debug=False, host="0.0.0.0", port=5000)