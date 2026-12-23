import os
import sys
from pathlib import Path
from flask import Flask, request, jsonify
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from common.database import initialize, connect, utc_now

DB_PATH = os.environ.get("PVC_DB_PATH", str(ROOT / "data" / "production_server.db"))
app = Flask(__name__)
initialize(DB_PATH)

@app.get("/api/health")
def health():
    return jsonify({"ok": True, "service": "PVC Production Server"})

@app.post("/api/sync")
def sync():
    body = request.get_json(silent=True) or {}
    device_id = str(body.get("device_id", "")).strip()
    changes = body.get("changes", [])
    cursor = str(body.get("cursor", "") or "")
    if not device_id:
        return jsonify({"error": "device_id is required"}), 400
    if not isinstance(changes, list) or len(changes) > 500:
        return jsonify({"error": "changes must be a list of at most 500 records"}), 400

    acked = []
    with connect(DB_PATH) as c:
        for item in changes:
            required = ["report_uuid", "production_date", "shift", "machine_number",
                        "product_name", "operator_name", "produced_quantity",
                        "waste_quantity", "description", "created_at", "updated_at"]
            if any(k not in item for k in required):
                continue
            if item["shift"] not in ("روزکار", "شب‌کار"):
                continue
            try:
                int(item["produced_quantity"])
                int(item["waste_quantity"])
            except (ValueError, TypeError):
                continue

            rid = str(item["report_uuid"])
            old = c.execute("SELECT updated_at FROM reports WHERE report_uuid=?", (rid,)).fetchone()
            # Idempotent upsert. For simultaneous edits, newest updated_at wins.
            # Server stamps accepted changes so other devices with a later cursor still receive them.
            accepted_updated_at = max(str(item["updated_at"]), utc_now())
            if old is None or str(item["updated_at"]) >= str(old["updated_at"]):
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
                  server_revision=reports.server_revision+1,
                  origin_device=excluded.origin_device
                """, (
                    rid, item["production_date"], item["shift"], item["machine_number"],
                    item["product_name"], item["operator_name"],
                    int(item["produced_quantity"]), int(item["waste_quantity"]),
                    item["description"], item["created_at"], accepted_updated_at,
                    int(item.get("deleted", 0)), int(item.get("server_revision", 0)),
                    device_id
                ))
            acked.append(rid)

        # ارسال تمام رکوردهای تغییرکرده بعد از cursor
        if cursor:
            rows = c.execute("""
                SELECT * FROM reports WHERE updated_at > ? ORDER BY updated_at LIMIT 2000
            """, (cursor,)).fetchall()
        else:
            rows = c.execute("SELECT * FROM reports ORDER BY updated_at LIMIT 2000").fetchall()

        result = [dict(r) for r in rows]
        server_cursor = max([r["updated_at"] for r in rows], default=utc_now())
        # اگر هیچ رکوردی نبود، زمان فعلی cursor می‌شود.
        if not rows:
            server_cursor = utc_now()

        pending = c.execute("SELECT COUNT(*) FROM reports").fetchone()[0]

    return jsonify({
        "acked": acked,
        "reports": result,
        "cursor": server_cursor,
        "pending": pending
    })

if __name__ == "__main__":
    # برای استفاده فقط در شبکه داخلی؛ برای شبکه‌های عمومی TLS و احراز هویت لازم است.
    app.run(host="0.0.0.0", port=5000, threaded=True)
