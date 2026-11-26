# FastBusiness MCP Server

MCP server cho FastBusiness (kiến trúc `mcp.server.MCPServer` / FastMCP + Pydantic v2): **query SQL**, **đọc XML entity**, **Kùzu Graph DB (Radar)**, **đọc file vật lý**, và **tra cứu lịch sử yêu cầu (search_qlyc)**.

## Cài đặt

```bash
pip install -r requirements.txt
```

## Entry points

- **`python -m fastbusiness_mcp.server`** — server chính (packaged, có license check), dùng cho Cursor/VS Code/exe.
- **`run_server.py`** — entry point cho PyInstaller build (chạy MCP).

## Cấu hình MCP (Cursor/VS Code)

```json
{
  "mcpServers": {
    "fastbusiness-mcp": {
      "command": "E:\\PythonProject\\mcp_fbo\\.venv\\Scripts\\python.exe",
      "args": ["-m", "fastbusiness_mcp.server"],
      "cwd": "E:\\PythonProject\\mcp_fbo"
    }
  }
}
```

## MCP Tools (8 tools)

| Tool | Mô tả |
|---|---|
| `query_database` | Chạy SQL & Phân tích Schema/Proc (tự động tra cứu DDL Table hoặc tóm tắt AST Proc/View/Function với ANTLR4) |
| `get_xml_entities` | Đọc entity XML (`content` / `path` / `list`) |
| `search_files` | Tìm chuỗi / tên file / định nghĩa symbol trong project FBO (local hoặc UNC) |
| `tool_help` | Hỏi route tool/mode/param trước khi gọi tool thật (Jev) |
| `read_local_file` | Đọc file controller FBO từ ổ cứng (`read_option=1`: raw, `2`: flat, `3`: summary_xml JSON gọn) |
| `search_qlyc` | Tra cứu lịch sử ticket / yêu cầu đã thực hiện |
| `clone_things` | Clone object SQL (table, proc, func, view) từ project nguồn sang project đích (Target-first, recursive deps, xuất file .sql) |
| `compare_things` | So sánh đa loại (`sql`, `table`, `xml`, `file`, `folder`) giữa 2 project hoặc 2 path đĩa/UNC → JSON agent-actionable (hunks line ranges, signals, next_actions) |

## Acceptance qua hook (Claude Code)

Chạy một lần trên mỗi máy, rồi khởi động lại Claude Code:

```bash
fastbusiness_mcp.exe install-hook     # cài hook, ẩn tool acceptance_xml
fastbusiness_mcp.exe uninstall-hook   # gỡ hook, hiện lại tool
```

Hook gom file `Controllers\{Dir,Grid,Filter}`, `Options\Message.xml` và `.aspx` được sửa trong dự án nằm dưới thư mục `CustomerPro` (XML phải trong `App_Data`; ổ map được đổi về UNC),
lint một lần khi agent kết thúc lượt; chỉ trả lỗi cho agent khi có `error` hoặc `information` thiếu cột.
Hook có ghi file (BOM, auto-fix). IDE khác Claude Code thì không cài, tool vẫn dùng như cũ.

## Modules

```
find_connect_by_path/   # Resolve Web.config → connection string
query_database/          # Connect + execute SQL
find_entity_by_xml/     # Đọc entity từ XML (lxml)
```

## Build executable

```bash
build_onedir.bat
```

Output: `dist/fastbusiness_mcp/fastbusiness_mcp.exe`
