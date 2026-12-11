import json
from pathlib import Path

from backend.integrations.aliyun_client import ServiceError

DATA_FILE = Path(__file__).resolve().parents[1] / "data" / "mock_data.json"


def query(order_id, data_need):
    try:
        records = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        record = records.get(order_id)
        if record is None:
            return None
        field = {"order_details": "order", "logistics_status": "logistics",
                 "return_status": "return_request"}[data_need]
        value = record[field]
        return {"order_id": order_id, "record_found": value is not None, "data": value}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ServiceError("MOCK_DATA_ERROR", "演示数据暂不可用，请检查后端数据文件。", 503, False) from None
