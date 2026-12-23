import sqlite3
import uuid
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime, timezone

def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")

@contextmanager
def connect(db_path):
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def initialize(db_path):
    with connect(db_path) as c:
        c.execute("""
        CREATE TABLE IF NOT EXISTS reports (
            report_uuid TEXT PRIMARY KEY,
            production_date TEXT NOT NULL,
            shift TEXT NOT NULL CHECK(shift IN ('روزکار','شب‌کار')),
            machine_number TEXT NOT NULL,
            product_name TEXT NOT NULL,
            operator_name TEXT NOT NULL,
            produced_quantity INTEGER NOT NULL DEFAULT 0,
            waste_quantity INTEGER NOT NULL DEFAULT 0,
            description TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            deleted INTEGER NOT NULL DEFAULT 0,
            server_revision INTEGER NOT NULL DEFAULT 0,
            origin_device TEXT NOT NULL DEFAULT ''
        )""")
        c.execute("""
        CREATE TABLE IF NOT EXISTS outbox (
            report_uuid TEXT PRIMARY KEY,
            queued_at TEXT NOT NULL,
            FOREIGN KEY(report_uuid) REFERENCES reports(report_uuid)
        )""")
        c.execute("""
        CREATE TABLE IF NOT EXISTS sync_state (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )""")
        c.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )""")
        c.execute("INSERT OR IGNORE INTO sync_state(key,value) VALUES('cursor','')")
        c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('device_id',?)",
                  ("device-" + uuid.uuid4().hex,))
        c.execute("CREATE INDEX IF NOT EXISTS idx_reports_date ON reports(production_date)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_reports_shift ON reports(shift)")

def get_setting(db_path, key, default=""):
    with connect(db_path) as c:
        row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

def get_device_id(db_path):
    return get_setting(db_path, "device_id")

def save_report(db_path, data):
    required = ("production_date", "shift", "machine_number", "product_name", "operator_name")
    for key in required:
        if not str(data.get(key, "")).strip():
            raise ValueError("فیلدهای تاریخ، شیفت، دستگاه، محصول و اپراتور الزامی هستند.")
    if data["shift"] not in ("روزکار", "شب‌کار"):
        raise ValueError("شیفت نامعتبر است.")
    date = str(data["production_date"]).strip()
    import re
    if not re.fullmatch(r"1[34]\d{2}/\d{2}/\d{2}", date):
        raise ValueError("تاریخ شمسی را به شکل 1405/10/02 وارد کنید.")
    try:
        produced = int(data.get("produced_quantity", 0))
        waste = int(data.get("waste_quantity", 0))
    except (ValueError, TypeError):
        raise ValueError("تعداد تولید و ضایعات باید عدد صحیح باشند.")
    if produced < 0 or waste < 0:
        raise ValueError("تعداد تولید و ضایعات نمی‌توانند منفی باشند.")

    now = utc_now()
    report_id = str(data.get("report_uuid") or uuid.uuid4())
    device_id = get_device_id(db_path)
    values = (
        report_id, date, data["shift"], str(data["machine_number"]).strip(),
        str(data["product_name"]).strip(), str(data["operator_name"]).strip(),
        produced, waste, str(data.get("description", "")).strip(),
        now, now, 0, 0, device_id
    )
    with connect(db_path) as c:
        c.execute("""
        INSERT INTO reports(
          report_uuid,production_date,shift,machine_number,product_name,
          operator_name,produced_quantity,waste_quantity,description,
          created_at,updated_at,deleted,server_revision,origin_device
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, values)
        c.execute("INSERT OR REPLACE INTO outbox(report_uuid,queued_at) VALUES(?,?)",
                  (report_id, now))
    return report_id

def update_report(db_path, report_uuid, data):
    """Update an existing report while preserving its UUID and creation time."""
    required = ("production_date", "shift", "machine_number", "product_name", "operator_name")
    for key in required:
        if not str(data.get(key, "")).strip():
            raise ValueError("فیلدهای تاریخ، شیفت، دستگاه، محصول و اپراتور الزامی هستند.")
    if data["shift"] not in ("روزکار", "شب‌کار"):
        raise ValueError("شیفت نامعتبر است.")
    date = str(data["production_date"]).strip()
    import re
    if not re.fullmatch(r"1[34]\d{2}/\d{2}/\d{2}", date):
        raise ValueError("تاریخ شمسی را به شکل 1405/10/02 وارد کنید.")
    try:
        produced = int(data.get("produced_quantity", 0))
        waste = int(data.get("waste_quantity", 0))
    except (ValueError, TypeError):
        raise ValueError("تعداد تولید و ضایعات باید عدد صحیح باشند.")
    if produced < 0 or waste < 0:
        raise ValueError("تعداد تولید و ضایعات نمی‌توانند منفی باشند.")
    now = utc_now()
    with connect(db_path) as c:
        cur = c.execute("""
            UPDATE reports SET production_date=?, shift=?, machine_number=?,
                product_name=?, operator_name=?, produced_quantity=?,
                waste_quantity=?, description=?, updated_at=?, deleted=0
            WHERE report_uuid=?
        """, (date, data["shift"], str(data["machine_number"]).strip(),
              str(data["product_name"]).strip(), str(data["operator_name"]).strip(),
              produced, waste, str(data.get("description", "")).strip(), now, report_uuid))
        if not cur.rowcount:
            raise ValueError("گزارش موردنظر پیدا نشد؛ فهرست را به‌روزرسانی کنید.")
        c.execute("INSERT OR REPLACE INTO outbox(report_uuid,queued_at) VALUES(?,?)",
                  (report_uuid, now))
    return report_uuid


def get_suggestions(db_path, column, prefix="", limit=30):
    """Return distinct local suggestions for the supported report fields."""
    allowed = {"product_name", "machine_number", "operator_name"}
    if column not in allowed:
        raise ValueError("ستون پیشنهاد نامعتبر است.")
    prefix = str(prefix or "").strip()
    sql = f"SELECT DISTINCT [{column}] AS value FROM reports WHERE deleted=0 AND TRIM([{column}])<>''"
    args = []
    if prefix:
        sql += f" AND [{column}] LIKE ?"
        args.append("%" + prefix + "%")
    sql += f" ORDER BY [{column}] COLLATE NOCASE LIMIT ?"
    args.append(int(limit))
    with connect(db_path) as c:
        return [r["value"] for r in c.execute(sql, args).fetchall()]


def list_reports(db_path, keyword="", shift="همه", date_from="", date_to="", include_deleted=False):
    sql = "SELECT * FROM reports WHERE 1=1"
    args = []
    if not include_deleted:
        sql += " AND deleted=0"
    if keyword.strip():
        like = "%" + keyword.strip() + "%"
        sql += """ AND (product_name LIKE ? OR machine_number LIKE ?
                         OR operator_name LIKE ? OR description LIKE ?
                         OR production_date LIKE ?)"""
        args.extend([like, like, like, like, like])
    if shift != "همه":
        sql += " AND shift=?"
        args.append(shift)
    if date_from:
        sql += " AND production_date>=?"
        args.append(date_from)
    if date_to:
        sql += " AND production_date<=?"
        args.append(date_to)
    sql += " ORDER BY production_date DESC, created_at DESC"
    with connect(db_path) as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]

def delete_report(db_path, report_uuid):
    now = utc_now()
    with connect(db_path) as c:
        cur = c.execute("""
        UPDATE reports SET deleted=1, updated_at=? WHERE report_uuid=? AND deleted=0
        """, (now, report_uuid))
        if cur.rowcount:
            c.execute("INSERT OR REPLACE INTO outbox(report_uuid,queued_at) VALUES(?,?)",
                      (report_uuid, now))
        return cur.rowcount > 0

def summary(db_path, date_from="", date_to=""):
    sql = """SELECT shift, COUNT(*) reports,
             COALESCE(SUM(produced_quantity),0) produced,
             COALESCE(SUM(waste_quantity),0) waste
             FROM reports WHERE deleted=0"""
    args = []
    if date_from:
        sql += " AND production_date>=?"
        args.append(date_from)
    if date_to:
        sql += " AND production_date<=?"
        args.append(date_to)
    sql += " GROUP BY shift"
    with connect(db_path) as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]

def pending_count(db_path):
    with connect(db_path) as c:
        return c.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]

def get_sync_batch(db_path):
    with connect(db_path) as c:
        rows = c.execute("""
        SELECT r.* FROM reports r JOIN outbox o USING(report_uuid)
        ORDER BY o.queued_at LIMIT 500
        """).fetchall()
        cursor = c.execute("SELECT value FROM sync_state WHERE key='cursor'").fetchone()[0]
        return [dict(r) for r in rows], cursor

def apply_sync_response(db_path, response):
    now = utc_now()
    with connect(db_path) as c:
        # پاسخ سرور برای هر شناسه‌ای که تأیید شده، از صف خارج می‌شود.
        for rid in response.get("acked", []):
            c.execute("DELETE FROM outbox WHERE report_uuid=?", (rid,))

        # داده‌های دریافتی با سیاست last-write-wins اعمال می‌شوند.
        for item in response.get("reports", []):
            existing = c.execute(
                "SELECT updated_at FROM reports WHERE report_uuid=?",
                (item["report_uuid"],)
            ).fetchone()
            if existing is None or item["updated_at"] > existing["updated_at"]:
                c.execute("""
                INSERT INTO reports(
                  report_uuid,production_date,shift,machine_number,product_name,
                  operator_name,produced_quantity,waste_quantity,description,
                  created_at,updated_at,deleted,server_revision,origin_device
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(report_uuid) DO UPDATE SET
                  production_date=excluded.production_date,
                  shift=excluded.shift,
                  machine_number=excluded.machine_number,
                  product_name=excluded.product_name,
                  operator_name=excluded.operator_name,
                  produced_quantity=excluded.produced_quantity,
                  waste_quantity=excluded.waste_quantity,
                  description=excluded.description,
                  updated_at=excluded.updated_at,
                  deleted=excluded.deleted,
                  server_revision=excluded.server_revision,
                  origin_device=excluded.origin_device
                """, (
                    item["report_uuid"], item["production_date"], item["shift"],
                    item["machine_number"], item["product_name"], item["operator_name"],
                    item["produced_quantity"], item["waste_quantity"], item["description"],
                    item["created_at"], item["updated_at"], item["deleted"],
                    item.get("server_revision", 0), item.get("origin_device", "")
                ))
                # اگر نسخه جدید از سرور دریافت شده، نباید دوباره به سرور ارسال شود.
                c.execute("DELETE FROM outbox WHERE report_uuid=?", (item["report_uuid"],))

        if response.get("cursor") is not None:
            c.execute("UPDATE sync_state SET value=? WHERE key='cursor'",
                      (response["cursor"],))
    return now
