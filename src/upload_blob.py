"""上傳資料夾內的 JSON / JSONL 到 Azure Blob Storage，超過 15 MiB 的檔案會先切檔。

用法：python src/upload_blob.py [<檔案或資料夾>] [--convert] [--folder <子資料夾>] [--files <檔名> ...] [--new-only] [--dry-run]

  --convert   上傳前先把 pickle_source/<資料夾>/ 底下的 .pickle / .pkl 轉成 <來源>/<資料夾>/<檔名>.json
              （搭配 --folder 只轉那一個；不加 --convert 就不會轉檔）
  --folder    只上傳來源資料夾底下的這個子資料夾（對應一個 index 資料夾，例如 aia_intent）
  --files     只上傳這些檔名（切檔後的 *_partN.json 也可以直接指定；可搭配 --folder 縮小範圍）
  --new-only  增量：略過容器裡已有的同名 Blob，舊 Blob 完全不動
              （重傳會改變修改時間，indexer 會當成新資料重新處理、重新打 embedding）
  --dry-run   只列出會上傳的檔案，不連線

設定（環境變數 → env/.env → env/.env.blob，與 indexer 共用 env/.env）：
  BLOB_CONNECTION  連線字串（帳號金鑰格式）
  BLOB_SOURCE      要上傳的檔案或資料夾（命令列沒給時使用）
  BLOB_CONTAINER   容器名稱（可省略，預設 intent-data）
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
DEFAULT_CONTAINER = "intent-data"  # BLOB_CONTAINER 沒設時使用，與 indexer 一致
ENV_FILES = (".env", ".env.blob")  # 依序讀取，env/ 相對於執行指令的資料夾
PICKLE_DIR = "pickle_source"  # --convert 的 pickle 來源：pickle_source/<資料夾>/*.pickle
PICKLE_SUFFIXES = (".pickle", ".pkl")


def load_setting(key):
    """環境變數優先；否則依序讀 env/.env、env/.env.blob（KEY=VALUE 每行一個，可有引號）。
    值為空時跳過，繼續找下一個檔案。"""
    value = os.environ.get(key)
    if value:
        return value
    for name in ENV_FILES:
        env_file = Path.cwd() / "env" / name
        if not env_file.is_file():
            continue
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, val = line.partition("=")
            val = val.strip().strip("\"'")
            if k.strip() == key and val:
                return val
    return None


def clean_connection(conn_str):
    """檢查並整理連線字串：含 # 代表後面黏著註解；每一段 key=value 前後的空白要去掉（否則會變成網址的一部分）。"""
    if "#" in conn_str:
        sys.exit("BLOB_CONNECTION 含有 #：請檢查 env 檔該行後面是否黏著註解（註解請另起一行）")
    return ";".join(part.strip() for part in conn_str.strip().split(";"))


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


def filter_plan(plan, folder, files):
    """--folder：只留 <folder>/ 底下的；--files：只留檔名（或相對路徑）在清單裡的。"""
    if folder:
        prefix = folder.strip("/") + "/"
        plan = [item for item in plan if item[0].startswith(prefix)]
        if not plan:
            sys.exit(f"來源裡沒有資料夾 {folder}")
    if files:
        wanted = set(files)
        found = {w for w in wanted for item in plan if item[0] == w or Path(item[0]).name == w}
        if wanted - found:
            sys.exit(f"找不到要上傳的檔案：{sorted(wanted - found)}（請確認檔名和 --folder）")
        plan = [item for item in plan if item[0] in wanted or Path(item[0]).name in wanted]
    return plan


def convert_pickles(out_root, subfolder, dry_run):
    """pickle_source/<資料夾>/*.pickle → <out_root>/<資料夾>/<檔名>.json（有給 subfolder 只轉那一個）。
    pickle 載入時會執行檔案裡的程式碼，只轉自己產生、信任的檔案。"""
    pickle_root = Path.cwd() / PICKLE_DIR
    if not pickle_root.is_dir():
        sys.exit(f"找不到 {pickle_root}（請在專案根目錄執行，pickle 放在 {PICKLE_DIR}/<資料夾>/ 底下）")
    if subfolder:
        names = [subfolder.strip("/")]
        if not (pickle_root / names[0]).is_dir():
            sys.exit(f"找不到 {pickle_root / names[0]}")
    else:
        names = sorted(d.name for d in pickle_root.iterdir() if d.is_dir())

    jobs = [
        (p, out_root / name / (p.stem + ".json"))
        for name in names
        for p in sorted((pickle_root / name).iterdir())
        if p.is_file() and p.suffix.lower() in PICKLE_SUFFIXES
    ]
    if not jobs:
        sys.exit(f"{pickle_root} 底下沒有 .pickle / .pkl 檔案")

    if not dry_run:
        import pickle

        from pickle_to_json import clean  # 延後匯入，不轉檔時不需要 pandas
    for src, dst in jobs:
        print(f"轉檔 {src.relative_to(pickle_root)} → {dst}" + ("（dry-run，不寫檔）" if dry_run else ""))
        if dry_run:
            continue
        with open(src, "rb") as f:
            data = pickle.load(f)
        dst.parent.mkdir(parents=True, exist_ok=True)
        with open(dst, "w", encoding="utf-8") as f:
            json.dump(clean(data), f, ensure_ascii=False, allow_nan=False)


def main():
    parser = argparse.ArgumentParser(description="上傳資料夾內的 JSON / JSONL 到 Azure Blob Storage（超過上限會先切檔）")
    parser.add_argument("source", nargs="?", help="要上傳的檔案或資料夾；不給則讀 BLOB_SOURCE")
    parser.add_argument("--folder", dest="subfolder", help="只上傳來源資料夾底下的這個子資料夾；不給則全部上傳")
    parser.add_argument("--files", nargs="+", help="只上傳這些檔名（切檔後的 *_partN.json 也可以）")
    parser.add_argument("--new-only", action="store_true", help="增量：略過容器裡已有的同名 Blob，舊 Blob 完全不動")
    parser.add_argument("--convert", action="store_true", help="上傳前先把 pickle_source/<資料夾>/ 的 pickle 轉成 JSON")
    parser.add_argument("--dry-run", action="store_true", help="只列出會上傳的檔案，不連線")
    args = parser.parse_args()

    # 容器、資料夾、來源都從 env/.env.blob（或同名環境變數）讀取
    args.container = load_setting("BLOB_CONTAINER") or DEFAULT_CONTAINER
    args.folder = load_setting("BLOB_FOLDER") or ""
    source = args.source or load_setting("BLOB_SOURCE")
    if not source:
        sys.exit("請在 env/.env.blob 設定 BLOB_SOURCE=<檔案或資料夾>，或在命令列指定")

    source = Path(source).resolve()
    if args.convert:
        if source.is_file():
            sys.exit("--convert 的來源要是資料夾（轉檔結果會輸出到 <來源>/<資料夾>/）")
        convert_pickles(source, args.subfolder, args.dry_run)
        if args.dry_run and not source.exists():
            return  # 輸出資料夾還沒建立，沒有東西可列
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

    plan = filter_plan(plan_uploads(source_dir, paths, MAX_SIZE_BYTES), args.subfolder, args.files)
    for relative, _, size, _ in plan:
        print(f"{args.container}/{blob_name(args.folder, relative)}  {size / 1024 / 1024:.2f} MiB")
    if args.dry_run:
        if args.new_only:
            print("（dry-run 不連線，--new-only 要正式上傳時才會略過容器裡已有的檔案；上面列的是全部）")
        return

    conn_str = load_setting("BLOB_CONNECTION")
    if not conn_str:
        sys.exit(
            f"找不到連線字串：請設定環境變數 BLOB_CONNECTION，或寫在 {Path.cwd() / 'env' / '.env'}"
            "（env/ 是相對於執行指令的資料夾，請在專案根目錄執行）"
        )
    conn_str = clean_connection(conn_str)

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

    if args.new_only:
        existing = {b.name for b in container.list_blobs()}
        skipped = [r for r, *_ in plan if blob_name(args.folder, r) in existing]
        plan = [item for item in plan if blob_name(args.folder, item[0]) not in existing]
        print(f"略過已存在的 {len(skipped)} 個檔案；要上傳 {len(plan)} 個")
        if not plan:
            return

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
