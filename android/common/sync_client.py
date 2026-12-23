import requests
from common.database import get_device_id, get_sync_batch, apply_sync_response

def synchronize(db_path, server_url, timeout=8):
    server_url = server_url.strip().rstrip("/")
    if not server_url:
        raise ValueError("نشانی سرور وارد نشده است.")
    changes, cursor = get_sync_batch(db_path)
    payload = {
        "device_id": get_device_id(db_path),
        "cursor": cursor,
        "changes": changes
    }
    response = requests.post(
        server_url + "/api/sync",
        json=payload,
        timeout=timeout
    )
    response.raise_for_status()
    data = response.json()
    apply_sync_response(db_path, data)
    return {
        "sent": len(data.get("acked", [])),
        "received": len(data.get("reports", [])),
        "pending": data.get("pending", 0)
    }
