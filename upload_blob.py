"""上傳資料夾內的 JSON / JSONL 到 Azure Blob Storage，超過 15 MiB 的檔案會先切檔。

用法：python upload_blob.py [<檔案或資料夾>] [--dry-run]

設定（環境變數 → env/.env.blob）：
  BLOB_CONNECTION  連線字串（帳號金鑰格式）
  BLOB_SOURCE      要上傳的檔案或資料夾（命令列沒給時使用）
  BLOB_CONTAINER   容器名稱
  BLOB_FOLDER      容器內資料夾（可省略，省略則放容器根目錄）
詳細說明見 README.md。
"""
import argparse
import json
import os
import sys
from pathlib import Path

CONTENT_TYPES = {".json": "application/json", ".jsonl": "application/x-ndjson"}
MAX_SIZE_BYTES = 15 * 1024 * 1024  # 單檔上限，超過就切檔


def load_setting(key):
    """環境變數優先；否則讀 env/.env.blob（KEY=VALUE 每行一個，可有引號）。"""
    value = os.environ.get(key)
    if value:
        return value
    env_file = Path.cwd() / "env" / ".env.blob"
    if not env_file.is_file():
        return None
    for line in env_file.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, val = line.partition("=")
        val = val.strip().strip("\"'")
        if k.strip() == key and val:
            return val
    return None


def collect_files(source_dir):
    """source_dir 底下所有 .json / .jsonl，依路徑排序。"""
    return sorted(p for p in source_dir.rglob("*") if p.is_file() and p.suffix.lower() in CONTENT_TYPES)


def blob_name(folder, relative):
    folder = folder.strip("/")
    return f"{folder}/{relative}" if folder else relative


def part_name(relative, index):
    """a/b.json -> a/b_part1.json"""
    p = Path(relative)
    return p.with_name(f"{p.stem}_part{index}{p.suffix}").as_posix()


def split_jsonl(path, max_bytes):
    """逐行切；單行就超過上限時獨立成一份。回傳 bytes 清單。"""
    parts, buf, size = [], [], 0
    with open(path, "rb") as f:
        for line in f:
            if not line.endswith(b"\n"):
                line += b"\n"
            if buf and size + len(line) > max_bytes:
                parts.append(b"".join(buf))
                buf, size = [], 0
            buf.append(line)
            size += len(line)
    if buf:
        parts.append(b"".join(buf))
    return parts


def split_json_array(items, max_bytes):
    """把陣列按元素切成多個 JSON 陣列；單一元素就超過上限時獨立成一份。回傳 bytes 清單。"""
    parts, buf, size = [], [], 2  # 2 = 外層 [ ]
    for item in items:
        encoded = json.dumps(item, ensure_ascii=False).encode("utf-8")
        added = len(encoded) + 1  # 逗號
        if buf and size + added > max_bytes:
            parts.append(b"[" + b",".join(buf) + b"]")
            buf, size = [], 2
        buf.append(encoded)
        size += added
    if buf:
        parts.append(b"[" + b",".join(buf) + b"]")
    return parts


def plan_uploads(source_dir, paths, max_bytes):
    """回傳 [(相對路徑, content_type, size, 來源)]；來源是 Path（原檔）或 bytes（切出來的內容）。"""
    plan = []
    for p in paths:
        relative = p.relative_to(source_dir).as_posix()
        content_type = CONTENT_TYPES[p.suffix.lower()]
        size = p.stat().st_size
        if not max_bytes or size <= max_bytes:
            plan.append((relative, content_type, size, p))
            continue

        if p.suffix.lower() == ".jsonl":
            parts = split_jsonl(p, max_bytes)
        else:
            data = json.loads(p.read_text(encoding="utf-8-sig"))
            if not isinstance(data, list):
                print(f"警告：{relative} 超過上限但最外層不是陣列，無法切檔，原樣上傳", file=sys.stderr)
                plan.append((relative, content_type, size, p))
                continue
            parts = split_json_array(data, max_bytes)

        for i, content in enumerate(parts, start=1):
            if len(content) > max_bytes:
                print(f"警告：{part_name(relative, i)} 單一元素/單行就超過上限（{len(content) / 1024 / 1024:.2f} MiB）", file=sys.stderr)
            plan.append((part_name(relative, i), content_type, len(content), content))
    return plan


def main():
    parser = argparse.ArgumentParser(description="上傳資料夾內的 JSON / JSONL 到 Azure Blob Storage（超過上限會先切檔）")
    parser.add_argument("source", nargs="?", help="要上傳的檔案或資料夾；不給則讀 BLOB_SOURCE")
    parser.add_argument("--dry-run", action="store_true", help="只列出會上傳的檔案，不連線")
    args = parser.parse_args()

    # 容器、資料夾、來源都從 env/.env.blob（或同名環境變數）讀取
    args.container = load_setting("BLOB_CONTAINER")
    if not args.container:
        sys.exit("請在 env/.env.blob 設定 BLOB_CONTAINER=<容器名稱>")
    args.folder = load_setting("BLOB_FOLDER") or ""
    source = args.source or load_setting("BLOB_SOURCE")
    if not source:
        sys.exit("請在 env/.env.blob 設定 BLOB_SOURCE=<檔案或資料夾>，或在命令列指定")

    source = Path(source).resolve()
    if source.is_file():
        if source.suffix.lower() not in CONTENT_TYPES:
            sys.exit(f"只支援 .json / .jsonl：{source}")
        source_dir, paths = source.parent, [source]
    elif source.is_dir():
        source_dir = source
        paths = collect_files(source_dir)
        if not paths:
            sys.exit(f"{source_dir} 底下沒有 .json / .jsonl 檔案")
    else:
        sys.exit(f"找不到檔案或資料夾：{source}")

    plan = plan_uploads(source_dir, paths, MAX_SIZE_BYTES)
    for relative, _, size, _ in plan:
        print(f"{args.container}/{blob_name(args.folder, relative)}  {size / 1024 / 1024:.2f} MiB")
    if args.dry_run:
        return

    conn_str = load_setting("BLOB_CONNECTION")
    if not conn_str:
        sys.exit(
            f"找不到連線字串：請設定環境變數 BLOB_CONNECTION，或寫在 {Path.cwd() / 'env' / '.env.blob'}"
            "（env/ 是相對於執行指令的資料夾，請在專案根目錄執行）"
        )

    # 延後匯入，讓 --dry-run 不需要安裝 azure-storage-blob
    from azure.core.exceptions import ResourceExistsError
    from azure.storage.blob import BlobServiceClient, ContentSettings

    service = BlobServiceClient.from_connection_string(conn_str)
    container = service.get_container_client(args.container)
    try:
        container.create_container()
        print(f"已建立容器 {args.container}")
    except ResourceExistsError:
        pass

    for relative, content_type, _, source in plan:
        name = blob_name(args.folder, relative)
        settings = ContentSettings(content_type=content_type)
        # overwrite=True：重新上傳會直接覆蓋同名 Blob
        if isinstance(source, bytes):
            container.upload_blob(name, source, overwrite=True, content_settings=settings)
        else:
            with open(source, "rb") as f:
                container.upload_blob(name, f, overwrite=True, content_settings=settings)
        print(f"已上傳 {name}")

    print(f"\n容器 {args.container} 目前內容：")
    for blob in container.list_blobs():
        print(f"  {blob.name}  {blob.size / 1024 / 1024:.2f} MiB  {blob.last_modified:%Y-%m-%d %H:%M:%S}")


if __name__ == "__main__":
    main()
