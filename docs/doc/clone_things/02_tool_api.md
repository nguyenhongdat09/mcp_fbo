# 02 — Tool API: `clone_things`

## 1. Đăng ký MCP

- **Tool name:** `clone_things`
- **File wiring:** `fastbusiness_mcp/mcp_app.py` (chỉ signature + doc; logic ở package riêng)
- **Gợi ý package:** `clone_things/` hoặc `cloneThings/` — pure service + thin MCP wrapper (xem `06_reuse_existing.md`, `08_implementation_checklist.md`)

## 2. Parameters

| Param | Type | Required | Default | Mô tả |
|-------|------|----------|---------|--------|
| `type` | `int` | không | `0` | `0` = SQL clone giữa 2 project; `1` = paste-for-edit; `3` = copy file/folder (hỗ trợ đổi tên `SRC->DST`, `suite:Old->New`, `rl()`, `rlx()`). Khác → `unsupported_type` |
| `object` | `str` | **có** | — | **type=0:** tên SQL hoặc path `.xml` seed. **type=1:** tên SQL / list **hoặc** path `.xml` seed. **type=3:** path file/folder/glob/suite hoặc cú pháp đổi tên `SRC->DST` |
| `project_source` | `str` | **có** | — | Absolute path project nguồn (root hoặc file trong project) |
| `project_target` | `str` | type=0: **có**; type=1/3: không | `""` | Absolute path project đích. **type=1 và type=3 được rỗng** (type=3 rỗng = cùng project nguồn) |
| `path_to_pasted` | `str` | không | `""` | Absolute path file `.sql` để append (type 0/1). Rỗng → tạo sql temp theo config |
| `mode_get` | `str` | không | `"proc"` | **Chỉ type=1.** Lọc kind khi seed XML: `proc`/`func`/`table`/`view`/`full` hoặc list `proc,func`. type=0 bỏ qua. Xem [11](./11_type1_paste_for_edit.md) |
| `mode_recursion` | `str` | không | `"0"` | **Chỉ type=1.** `"0"` = không deps; `"1"` = đệ quy deps như type=0. type=0 bỏ qua |
| `confirm_overwrite`| `bool`| không | `false` | **Chỉ type=3.** `true` = cho phép ghi đè file đích đã tồn tại |

### 2.1. Tham số nội bộ / optional mở rộng v1 (khuyến nghị có sẵn, default an toàn)

Implementer **được phép** thêm các param optional sau (không bắt buộc Agent truyền), để khớp `query_database`:

| Param | Default | Mục đích |
|-------|---------|----------|
| `schema` | `"dbo"` | Schema mặc định khi object không có prefix |
| `db_type` | `"app"` | `app` \| `sys` — connection app/sys |
| `max_objects` | `50` | Giới hạn số object xử lý trong 1 lần gọi (anti runaway) |
| `exclude_like` | default infra patterns | Regex loại trừ khỏi enqueue dependency |
| `open_file` | `false` | Có mở editor sau khi ghi hay không. Param MCP default `false` — agent không truyền → không bật editor. `config.yaml clone_things.open_file` chỉ áp dụng khi caller không truyền param (người dùng gọi tay vẫn mở được). File mở vào cửa sổ đang có, không tạo cửa sổ mới |

Nếu chưa thêm param MCP, vẫn phải đọc tương đương từ `config.yaml` + hard default trong code.

## 3. Phân loại `object`

### type=0

```
object.strip()
  → ends with .xml (case-insensitive) OR path tồn tại là file .xml
       → mode_seed = "xml"
  → else
       → mode_seed = "sql_name"
```

**Lưu ý:** Với `type=0`, XML **không** bị clone như file; chỉ dùng để **seed** danh sách SQL object.

### type=1

```
object.strip()
  → .xml → mode_seed = "xml" → summary_xml → lọc theo mode_get
  → else → mode_seed = "sql_name" → parse list tên (mode_get không lọc list)
```

Chi tiết `mode_get` / `mode_recursion`: [11_type1_paste_for_edit.md](./11_type1_paste_for_edit.md).

### type=3

Copy file / folder giữa 2 project hoặc trong cùng 1 project (`project_target` rỗng / giống `project_source`):
- **Cú pháp giữ nguyên tên:** `path/to/file.xml`, `path/to/dir/`, `glob:Config/*.ent`, `suite:OldVoucher`
- **Cú pháp đổi tên `SRC->DST`:**
  - `Dir/MRTran.xml->Dir/DDVTran.xml` (đổi tên chỉ định)
  - `Dir/MRTran.xml->Backup/` (chuyển thư mục giữ nguyên tên)
  - `Dir/MRTran.xml->rl(s,2,DDV)` (pattern thay thế đầu/cuối: `rl(s|e, N, VALUE)` giữ extension)
  - `Dir/MRTran.xml->rl(MR,DDV)` (pattern thay chuỗi: `rl(FROM, TO)` giữ extension)
  - `Dir/MRTran.xml->rlx(MR,DDV)` (pattern thay thế trên cả basename + extension)
  - `suite:MRTran->DDVTran` hoặc `suite:MRTran->rlx(MRTran,DDVTran)` (đổi tên bộ suite)
- **Same-source guard:** Nếu file nguồn và file đích cùng là một file vật lý (`src_file.resolve() == tgt_file.resolve()`), MCP trả status `same_source_target`, đưa vào `skipped_same_source[]` và không ghi đè lên chính nó.

### type=5

Tạo file `.sql` temp **rỗng (UTF-8 BOM)** trong `clone_things.sql_temp_folder` để agent viết script tay (proc/script mới cho user F5) — thay vì tự tạo `.sql` trong workspace:

- Chỉ cần `project_source` (abs path project — dùng đặt tên file `{project}.sql`, suffix ` (2)`, ` (3)` nếu trùng); `object` không bắt buộc.
- `path_to_pasted` rỗng = auto-temp; truyền path `.sql` = tạo/dùng đúng file đó (file mới có BOM, file có sẵn giữ nguyên).
- Trả `path_to_pasted` + `hint` nhắc Edit/Write vào file rồi `query_database` query_type=3 (PARSEONLY) trước khi báo user F5.

### type=6

**Save-as / copy từ chức năng có sẵn** — BA hay viết "thêm mới X *save as / copy từ* chức năng Y". Một call làm 3 việc:

```
object = "saveas:<src>-><new_ctrl>"
```

- `<src>`: `ctrl:zclctt` (tên controller trực tiếp) | `title:Báo cáo lưu chuyển tiền tệ...` (tìm theo `<title v>`) | tên trần `zclctt` / path `.xml` (auto = ctrl) | text có space/dấu (auto = title).
- **Title resolve:** **quét `<title v="...">` trên disk** trong `App_Data/Controllers/{Filter,Report,Grid,Dir,Lookup,Query,View}`. Không thấy → `source_not_found` (nhắc hỏi user — project có thể chỉ có `.f`); nhiều controller match → `ambiguous_source` + `candidates[]` (không auto-pick — candidate KHÔNG hậu tố `Graph`/`Group`/`Detail`/`Form` được gắn `suggested=true`, message gợi ý phân biệt thêm bằng `search_files` pattern `Controller="<stem>"` trên `Main/`).
- **Suite clone:** delegate type=3 `suite:Old->New` — copy + đổi tên mọi file suite (Filter/Grid/Dir/Report/Lookup/Query/Notify/Include/Templates/`Main/*.aspx`...). Giữ nguyên semantics: `execute=False` = dry-run, `overwrite` cần `confirm_overwrite`. Ngoài templated + prefix-scan, suite còn bắt:
  - **`Templates/Excel/*.xlsx`** (trong `SUITE_SCAN_DIRS`) và mọi file khai báo `templateFile=`/`reportFile=` trong Report XML — kể cả tên **lệch prefix** controller (vd `rpt_gltc5t_01.xlsx`) → warning `suite_templates_found`.
  - **`Main/*.aspx` detect theo nội dung**: nếu `Main/{ctrl}.aspx` không tồn tại, quét `Main/*.aspx` tìm `Controller="<ctrl>"` (≤64KB/file, ≤200 file) → auto-add + warning `suite_aspx_detected`; không thấy → `suite_aspx_missing` kèm gợi ý `search_files`.
- **SQL export:** extract `sql.procs` từ XML nguồn (qua `summary_xml`) → export từng proc dạng ALTER vào **1 file .sql temp** (UTF-8 BOM) — **giữ nguyên tên nguồn, KHÔNG auto-rename**; agent đổi tên trong file theo tên user gửi. Proc encrypted/không tìm thấy → `sql_objects_encrypted` / `sql_objects_unresolved` + warning (không fail cả flow).
- Trả thêm `source_ctrl`, `source_title`, `dest_ctrl`, `sql_objects[]`, `skipped_same_source[]`, `next_steps[]` (đổi tên proc, sửa `<title v>`, đăng ký menu, PARSEONLY + bullets điều kiện):
  - `.aspx` detect được → nhắc review; same-project save-as bị skip same-name (`skipped_same_source`) → copy tay + đổi tên + sửa `Controller=` trỏ ctrl mới.
  - `*.xsd` denied (schema dataset designer sinh) → liệt kê file + hướng tạo lại/copy tay.
  - `*Graph.xml` trong suite → clone chỉ đổi **tên file**, nội dung vẫn trỏ `entity`/`Identification` nguồn — sửa tay sau clone (nút Đồ thị còn cần aspx `LoadControl("Chart.ascx")`).
  - Không có `Templates/Excel` → nhắc clone/tạo mẫu Excel tay (skill `fbo-excel-pivot-template`).

## 4. Validation (fail-fast)

Trả lỗi dạng chuẩn MCP (string hoặc JSON error — thống nhất với `format_execution_error` hiện có). Bảng mã:

| Điều kiện | `error_code` | Message gợi ý |
|-----------|--------------|---------------|
| Thiếu `object` / rỗng | `invalid_object` | object is required (trừ type=2 truyền `table`, type=5 không cần object) |
| Thiếu `project_source` | `invalid_project_source` | project_source is required |
| Thiếu `project_target` khi **type=0** | `invalid_project_target` | project_target is required |
| `project_target` rỗng khi **type=1** | *(không lỗi)* | bỏ qua target |
| `type` ∉ `{0,1,2,3,4,5,6}` | `unsupported_type` | type={n} not implemented |
| type=6 `object` sai grammar | `invalid_object` / `invalid_rename` | phải dạng `saveas:<src>-><new_ctrl>` |
| type=6 title không match controller nào | `source_not_found` | kèm hướng dẫn hỏi user / `ctrl:` |
| type=6 title match nhiều controller | `ambiguous_source` | kèm `candidates[]` để user chọn |
| type=6 ctrl nguồn không có file suite | `suite_empty` | project có thể chỉ có `.f` |
| type=1 `mode_get` không còn kind hợp lệ | `invalid_mode_get` | |
| type=1 `mode_recursion` ∉ {0,1} | `invalid_mode_recursion` | |
| Không resolve được Web.config source | `invalid_project_source` | cannot resolve connection from project_source |
| Không resolve được Web.config target (type=0) | `invalid_project_target` | cannot resolve connection from project_target |
| `path_to_pasted` có giá trị nhưng parent folder không tồn tại **và** path ngoài `sql_temp_folder`/`Scripts` | `invalid_path_to_pasted` | parent directory does not exist (trong `sql_temp_folder`/`Scripts` thì tự tạo parent) |
| `path_to_pasted` trỏ tới path không phải `.sql` | `invalid_path_to_pasted` | path_to_pasted must be a .sql file |
| `path_to_pasted` rỗng và `sql_temp_folder` trống / không tồn tại | `sql_temp_folder_not_configured` | giống NewSqlTemp: chưa cấu hình thư mục |
| XML seed (type=0 hoặc type=1) nhưng file không tồn tại | `xml_not_found` | XML path not found |
| XML seed nhưng không summary được | `xml_summary_failed` | kèm lý do; **không** fallback silent sang raw full XML |

### 4.1. Path bắt buộc absolute cho project_*

- `project_source` / `project_target`: **bắt buộc absolute** (giống tinh thần `reference_file` FBOGraph).
- Relative → `invalid_project_source` / `invalid_project_target` với message rõ.
- Cho phép truyền path file bên trong project (ví dụ `...\Dir\SVTran.xml`) — resolver đi lên `Web.config` / cắt trước `App_Data`.

## 5. Signature gợi ý (Python / MCP)

```python
@server.tool(name="clone_things")
def clone_things_tool(
    object: Annotated[str, Field(description="type=0/1: tên SQL hoặc path .xml seed; type=1 cũng nhận list tên")],
    project_source: Annotated[str, Field(description="Absolute path project nguồn (hoặc file trong project)")],
    project_target: Annotated[str, Field(description="Absolute path project đích; type=1 được rỗng")] = "",
    type: Annotated[int, Field(default=0, description="0=clone 2 project; 1=paste-for-edit")] = 0,
    path_to_pasted: Annotated[
        str,
        Field(default="", description="File .sql để append; rỗng = tạo sql temp + mở editor"),
    ] = "",
    mode_get: Annotated[
        str,
        Field(default="proc", description="type=1 only: lọc kind seed XML — proc|func|table|view|full hoặc list"),
    ] = "proc",
    mode_recursion: Annotated[
        str,
        Field(default="0", description="type=1 only: 0=không deps; 1=đệ quy deps như type=0"),
    ] = "0",
) -> str:
    ...
```

Return: **JSON string** đúng schema `04_json_response.md` (nhánh type=0 hoặc type=1). Khi exception không kiểm soát → `format_execution_error("clone_things", e)`.

## 6. Side effects (phải document trong tool description)

1. **Ghi / tạo file** trên đĩa (`path_to_pasted` hoặc sql temp).
2. **Mở editor** (subprocess / `os.startfile`) nếu `open_file` hiệu lực. Editor họ VS Code (code/cursor/antigravity) **không bao giờ tạo cửa sổ mới**: nếu detect được cửa sổ đang mở workspace là thư mục cha của project root (đọc `%APPDATA%\<Product>\Backups\*\workspaces.json`, chuẩn hóa UNC/ổ map trước khi so) → `exe <workspace> <file>`; không detect được → `exe --reuse-window --goto <file>` (cửa sổ active gần nhất). File trong `%TEMP%\...\scratchpad` của agent cũng không tự mở. Kết quả trả `opened` + `open_reason` (tắt bởi config / không mở được / đã mở vào cửa sổ nào).
3. **Đọc** catalog + definition từ SQL Server (type=0: source+target; type=1: chỉ source) — **không** INSERT/UPDATE/DROP.
4. **type=1:** không deploy dù config `execute_clone=true`.

Tool description MCP phải nêu rõ hai mode và: script nằm trong file, không trả full SQL trong JSON.

## 7. Idempotency

- **type=0:** Gọi lại cùng `path_to_pasted` → **append thêm** (có blank line), không truncate file cũ. Object đã có trong `visited` trong **một** lần gọi → không xử lý lại.
- **type=1:** Gọi lại cùng object đã có `CREATE`/`ALTER` trong file → `skipped_already_in_file`, **không** paste trùng.
- `path_to_pasted=""` → tạo file **mới** (tên tăng `(2)`, `(3)`…) — parity `createSqlTempFile`.
- Mọi file `.sql` output (auto-temp **và** `path_to_pasted`) được ghi vào manifest `.fbo_sql_temp_source.json` cạnh file (`{file_path.lower()}: {object_name, group_label, db_type, server, database, created_at}`) — extension fbo-autocomplete đọc manifest này để auto-switch DB trên status bar khi user click file.

## 8. Quyền / an toàn

- Không log password connection.
- Không ghi connection string vào file `.sql`.
- Header comment trong `.sql` chỉ chứa: tên object, object_type, nguồn, mode (clone vs paste-edit); timestamp optional.
