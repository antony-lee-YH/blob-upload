# Blob Upload

把本機的 JSON / JSONL 檔案或資料夾批次上傳到 Azure Blob Storage，為全量更新。

# Features

### 1. 上傳到 Blob（`upload_blob.py`）

- 上傳單一檔案或資料夾內所有 `.json` / `.jsonl`，資料夾保留子資料夾結構
- 超過 15 MiB 自動切成 `_part1`、`_part2`…（`.jsonl` 逐行切；`.json` 最外層是陣列時按元素切）
- 容器不存在時自動建立；同名 Blob 直接覆蓋
- `--dry-run` 只列出會上傳的檔案，不連線
- 容器、資料夾、來源等設定寫在 `env/.env.blob`

### 2. pickle 轉 JSON（`pickle_to_json.py`）

- 把 `.pickle` 轉成 `.json`，再交給上傳功能使用

# Tech Stack

- Python 3.10+
- [uv](https://docs.astral.sh/uv/)（建立虛擬環境、安裝套件）
- [azure-storage-blob](https://pypi.org/project/azure-storage-blob/)（Azure Blob Storage SDK）
- [pandas](https://pandas.pydata.org/)（載入含 DataFrame 的 pickle）

# Getting Started

### 環境需求

- [uv](https://docs.astral.sh/uv/)（Python 3.10 以上；本機沒有時 uv 可自動下載）
- 功能 1 另需一個 Azure 儲存體帳戶，以及它的**帳號金鑰格式**連線字串（`DefaultEndpointsProtocol=https;AccountName=...;AccountKey=...`）。managed identity 的 `ResourceId=...` 格式不能用來上傳。
- 取得連線字串：Azure Portal → 儲存體帳戶 → 存取金鑰 → 連接字串。沒有權限請向管理者申請。

### 安裝

在專案根目錄，用 uv 建立虛擬環境並安裝套件：

```powershell
uv venv
.venv\Scripts\Activate.ps1
uv pip install -r requirements.txt
```

`requirements.txt` 包含 `azure-storage-blob`與 `pandas`。

## 功能 1：上傳到 Blob

**1. 設定連線資訊**

建立 `env/.env.blob`，直接貼上下列內容：

```
BLOB_CONNECTION=DefaultEndpointsProtocol=https;AccountName=...;AccountKey=...;EndpointSuffix=core.windows.net
BLOB_CONTAINER=mycontainer
BLOB_FOLDER=v1
BLOB_SOURCE=test.json
```

| 設定 | 說明 |
|---|---|
| `BLOB_CONNECTION` | 必填。換成自己的連線字串，一行，不要換行 |
| `BLOB_CONTAINER` | 必填。容器名稱，3–63 字元，只能小寫字母、數字、連字號；不存在會自動建立 |
| `BLOB_FOLDER` | 選填。容器內資料夾；省略則放容器根目錄 |
| `BLOB_SOURCE` | 必填（或在命令列指定）。要上傳的單一檔案或資料夾 |

也可以改用同名環境變數（優先於 env 檔）。請在專案根目錄執行（`env/` 與相對路徑都以執行指令的資料夾為準）。

> **不要 commit `env/`**：裡面有儲存體帳戶金鑰。

**2. 執行**

建議先 dry-run 確認要上傳哪些檔案：

```powershell
python upload_blob.py --dry-run
```

輸出範例（`BLOB_SOURCE=test.json`）：

```
mycontainer/v1/test.json  0.00 MiB
```

確認無誤再正式上傳：

```powershell
python upload_blob.py
```

每傳完一個印出 `已上傳 <blob 名稱>`，最後列出容器目前所有 Blob。請核對檔案數量與 dry-run 一致、更新時間是剛剛、沒有不該存在的舊檔。

**命令列參數**

```powershell
python upload_blob.py [檔案或資料夾] [--dry-run]
```

| 參數 | 說明 |
|---|---|
| `<檔案或資料夾>` | 選填，不給則讀 `BLOB_SOURCE`。資料夾會遞迴上傳底下所有 `.json` / `.jsonl`，其他副檔名略過 |
| `--dry-run` | 只列出會上傳的檔案（含切檔後的 part），不連線 |

**注意事項**

- **同名覆蓋，但不會刪除多餘的檔案。** 例如上次切成 `a_part1`、`a_part2`，這次資料變少只切出 `a_part1`，舊的 `a_part2` 還在，下游仍會讀到。part 數量變少時，先到 Portal 手動清掉多餘的 Blob。
- **切檔大小是 UTF-8 位元組數**，單一元素（或單行）本身就超過 15 MiB 時無法再切，會獨立成一份並印出警告。
- **`.json` 最外層不是陣列**時無法切檔，超過 15 MiB 會原樣上傳並印出警告。
- **輸出是 `.jsonl` 時**，下游讀取端要用對應的解析模式（例如 Azure AI Search indexer 的 `jsonLines`，預設是 `jsonArray`）。

## 功能 2：pickle 轉 JSON

```powershell
python pickle_to_json.py <來源.pickle> [輸出.json]
```

- 不給輸出路徑時，輸出到同資料夾、同檔名的 `.json`。
- `set`、`tuple`、日期、`Decimal`、`bytes`、pandas（DataFrame / Series）、numpy 與一般物件會轉成可序列化的值；中文保留原樣。
- 轉出來的 JSON 最外層是陣列時，超過 15 MiB 會在上傳時自動切檔；最外層不是陣列則無法切檔。
- **只轉換自己產生、信任的 pickle**：載入 pickle 會執行檔案裡的程式碼。

轉完後把 `BLOB_SOURCE` 指向輸出的 JSON（或在命令列指定），再依功能 1 用 `--dry-run` 確認後上傳。
