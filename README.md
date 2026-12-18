# Blob Upload

## 安裝與設定

```powershell
uv venv
.venv\Scripts\Activate.ps1
uv pip install -r requirements.txt
```

建立 `env/.env.blob`（不要 commit）：

```
BLOB_CONNECTION=DefaultEndpointsProtocol=https;AccountName=...;AccountKey=...;EndpointSuffix=core.windows.net
```

## 使用方式

請在專案根目錄執行。

**有 pickle**：放到 `pickle_source/<index 名稱>/`，加 `--convert` 會先轉成 JSON 再上傳：

```powershell
python src/upload_blob.py upload_folder --convert
```

**已經有 JSON**（放在 `upload_folder/<index 名稱>/`）：不用 `--convert`，直接上傳：

```powershell
python src/upload_blob.py upload_folder
```

## 各 index 的上傳指令

只上傳單一 index（已經有 JSON）：

```powershell
python src/upload_blob.py upload_folder --folder aia_intent
python src/upload_blob.py upload_folder --folder brand_mapping
python src/upload_blob.py upload_folder --folder crm_insight
python src/upload_blob.py upload_folder --folder faqData
python src/upload_blob.py upload_folder --folder genio_intent
python src/upload_blob.py upload_folder --folder hint_vec
python src/upload_blob.py upload_folder --folder model_replacement
python src/upload_blob.py upload_folder --folder onlychat_segments
python src/upload_blob.py upload_folder --folder productline_mapping
python src/upload_blob.py upload_folder --folder tech_support
```

單一 index 從 pickle 轉檔再上傳（`--convert`）：

```powershell
python src/upload_blob.py upload_folder --folder aia_intent --convert
python src/upload_blob.py upload_folder --folder brand_mapping --convert
python src/upload_blob.py upload_folder --folder crm_insight --convert
python src/upload_blob.py upload_folder --folder faqData --convert
python src/upload_blob.py upload_folder --folder genio_intent --convert
python src/upload_blob.py upload_folder --folder hint_vec --convert
python src/upload_blob.py upload_folder --folder model_replacement --convert
python src/upload_blob.py upload_folder --folder onlychat_segments --convert
python src/upload_blob.py upload_folder --folder productline_mapping --convert
python src/upload_blob.py upload_folder --folder tech_support --convert
```

## 常用選項

| 選項 | 說明 |
|---|---|
| `--folder <index 名稱>` | 只處理其中一個 index，例如 `--folder hint_vec` |
| `--new-only` | 只傳容器裡還沒有的檔案，已有的不動 |
| `--dry-run` | 只列出會轉檔、上傳的檔案，不寫檔也不上傳 |
