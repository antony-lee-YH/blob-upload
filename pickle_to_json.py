"""把 .pickle 轉成 .json。

用法：python pickle_to_json.py <來源.pickle> [輸出.json]
不給輸出路徑時，輸出到同資料夾、同檔名的 .json。

注意：pickle 載入時會執行檔案裡的程式碼，只轉換自己產生、信任的檔案。
"""
import json
import pickle
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path


def to_jsonable(obj):
    """json.dump 不認得的型別（set、bytes、日期、pandas、numpy…）轉成可序列化的值。"""
    if isinstance(obj, (set, frozenset, tuple)):
        return list(obj)
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, bytes):
        return obj.decode("utf-8", errors="replace")
    if hasattr(obj, "to_dict"):  # pandas DataFrame / Series
        return obj.to_dict(orient="records") if hasattr(obj, "columns") else obj.to_dict()
    if hasattr(obj, "tolist"):  # numpy array / scalar
        return obj.tolist()
    if hasattr(obj, "__dict__"):  # 一般物件
        return vars(obj)
    raise TypeError(f"無法轉成 JSON：{type(obj).__name__}")


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    src = Path(sys.argv[1])
    dst = Path(sys.argv[2]) if len(sys.argv) > 2 else src.with_suffix(".json")
    if not src.is_file():
        sys.exit(f"找不到檔案：{src}")

    with open(src, "rb") as f:
        data = pickle.load(f)

    with open(dst, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, default=to_jsonable)

    size = dst.stat().st_size / 1024 / 1024
    kind = f"{type(data).__name__}，共 {len(data)} 筆" if hasattr(data, "__len__") else type(data).__name__
    print(f"已輸出 {dst}  {size:.2f} MiB（{kind}）")


if __name__ == "__main__":
    main()
