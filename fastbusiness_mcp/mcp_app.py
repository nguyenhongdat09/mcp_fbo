"""FastBusiness MCP Server Application — MCPServer (FastMCP pattern) + Pydantic v2."""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Annotated, Any, Dict, List, Literal, Optional, Union
import yaml
from pydantic import Field
from mcp.server import MCPServer
from mcp.server.mcpserver.context import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from .config_paths import acceptance_via_hook
from .utils.logger import setup_logger
from .tool_errors import format_execution_error, format_validation_error_message

from query_database import query_database
from query_database.formatter import format_query_result
from find_entity_by_xml import get_xml_entities
from find_entity_by_xml.formatter import format_entity_result

from xml_fbograph.mcp_tools import mcp_read_local_file
from xml_fbograph.utils.any_path import (
    known_projects,
    project_switch_message,
    resolve_any_path,
)

from search_qlyc import search_qlyc
from search_qlyc.formatter import format_search_result

from clone_things import clone_things
from clone_things.formatter import format_clone_result

from compare_things import compare_things
from compare_things.formatter import format_compare_result

from search_files import search_files

from acceptance_xml import acceptance_xml
from acceptance_xml.formatter import format_acceptance_result

from jev import load_jev_config
from config import TOOLS_ENABLED

logger = setup_logger(__name__)

# Khởi tạo instance MCPServer
server = MCPServer("fastbusiness-mcp-server")

_CONFIG: dict | None = None
_CONFIG_MTIMES: dict[str, float] = {}


def _config_source_mtimes() -> dict[str, float]:
    """mtime của config.yaml + config_path.yaml đã resolve (reload khi file đổi)."""
    from fastbusiness_mcp.config_paths import (
        resolve_config_path,
        resolve_config_path_local,
    )

    mtimes: dict[str, float] = {}
    for f in (
        resolve_config_path("config.yaml"),
        resolve_config_path_local("config_path.yaml"),
    ):
        if f is not None:
            try:
                mtimes[str(f)] = f.stat().st_mtime
            except OSError:
                mtimes[str(f)] = -1.0
    return mtimes


def load_config(config_path: str = "config.yaml") -> dict:
    """Tải file cấu hình config.yaml và merge đường dẫn máy từ config_path.yaml."""
    global _CONFIG, _CONFIG_MTIMES
    from fastbusiness_mcp.config_paths import (
        resolve_config_path,
        load_machine_paths,
        merge_config_with_machine_paths,
    )

    resolved = resolve_config_path(config_path)
    cfg: dict = {}
    if resolved is None:
        logger.warning(f"Config not found: {config_path}, using defaults")
    else:
        try:
            with open(resolved, "r", encoding="utf-8") as f:
                cfg = yaml.safe_load(f) or {}
            rag = cfg.get("rag_qlyc") or {}
            if rag.get("base_url"):
                logger.info(f"Loaded config from {resolved} (rag_qlyc.base_url={rag.get('base_url')})")
            else:
                logger.info(f"Loaded config from {resolved}")
        except Exception as e:
            logger.warning(f"Failed to load config {resolved}: {e}, using defaults")
            cfg = {}

    machine = load_machine_paths()
    if machine:
        logger.info(f"Loaded machine paths: {list(machine.keys())}")
    cfg = merge_config_with_machine_paths(cfg, machine)

    sql_path = cfg.get("clone_things", {}).get("sql_temp_folder", "")
    logger.info(f"Effective paths: sql_temp_folder='{sql_path}'")

    _CONFIG = cfg
    _CONFIG_MTIMES = _config_source_mtimes()
    return _CONFIG


def get_config() -> dict:
    """Lấy cấu hình hiện tại (tự động load nếu chưa khởi tạo; tự reload khi
    config.yaml/config_path.yaml đổi mtime — không cần restart MCP)."""
    global _CONFIG
    if _CONFIG is None:
        _CONFIG = load_config()
        return _CONFIG
    try:
        if _config_source_mtimes() != _CONFIG_MTIMES:
            logger.info("Config file changed — reloading config.yaml/config_path.yaml")
            _CONFIG = load_config()
    except Exception:
        pass
    return _CONFIG


def set_config(cfg: dict) -> None:
    """Đặt cấu hình thủ công (hữu ích khi test)."""
    global _CONFIG
    _CONFIG = cfg


def _maybe_tool(name: str, **kwargs):
    """server.tool nếu TOOLS_ENABLED[name]=True, ngược lại decorator rỗng
    (tool không đăng ký -> không hiện trên IDE). Flag ở config.py root.
    acceptance_xml còn bị ẩn khi config_path.yaml bật acceptance_via_hook."""
    if name == "acceptance_xml" and acceptance_via_hook():
        logger.info("Tool 'acceptance_xml' ẩn: acceptance_via_hook=true (chạy qua hook)")
        return lambda fn: fn
    if TOOLS_ENABLED.get(name, True):
        # Tool trả str (đã json.dumps) -> structured output tự sinh chỉ bọc
        # {"result": "<chuỗi>"}: escape 2 lần + gửi trùng content. Tool nào trả
        # dict/model thật thì truyền structured_output=True.
        kwargs.setdefault("structured_output", False)
        return server.tool(name=name, **kwargs)
    logger.info(f"Tool '{name}' disabled qua config.py TOOLS_ENABLED")
    return lambda fn: fn


# ============================================================================
# TOOL 1: query_database
# ============================================================================
@_maybe_tool(
    "query_database",
    annotations=ToolAnnotations(readOnlyHint=True),
)
def query_database_tool(
    file_path: Annotated[
        str,
        Field(description="BẮT BUỘC cho mọi call (kể cả query thuần DB hay mode='search') — path BẤT KỲ trong project FBO để resolve connection qua Web.config — abs file/dir (local/UNC) hoặc relative ('Grid/SOTran.xml', 'Web.config', project root). Relative tự resolve qua sticky project context sau call abs đầu tiên."),
    ],
    query: Annotated[
        str,
        Field(
            default="",
            description="Tên object (type=0: bảng hoặc proc/view/function), SQL inline (type=1), hoặc path .sql (type=2/3). Không bắt buộc khi mode='search' (dùng object_name/references).",
        ),
    ] = "",
    query_type: Annotated[
        int,
        Field(
            default=1,
            description="0=object (tự nhận bảng/proc/view/function), 1=SQL inline (default), 2=file .sql, 3=check file .sql qua SET PARSEONLY (parse-only, không execute — dùng trước khi deploy script; báo mọi lỗi syntax kèm dòng file gốc)",
        ),
    ] = 1,
    db_type: Annotated[
        Literal["app", "sys"],
        Field(default="app", description="app hoặc sys (default: app)"),
    ] = "app",
    max_rows: Annotated[
        int,
        Field(default=20000, description="Giới hạn số dòng trả về (default: 20000)"),
    ] = 20000,
    mode: Annotated[
        Literal["summary", "snippet", "full", "search", "lookup"],
        Field(
            default="summary",
            description="Chế độ phân tích khi query_type=0 với proc/view/function: 'summary'=JSON tóm tắt (params, tables, calls, signals); 'snippet'=trích xuất code theo keywords/zones; 'full'=trả full source code. 'search'=tìm DB object theo object_name (LIKE) hoặc references (literal trong definition — 'proc nào dùng bảng/field X'), bỏ qua query/query_type. 'lookup'=tra CHỨC NĂNG theo query = mã CT (DDV) | controller (DDVTran) | menu_id | cụm tiêu đề menu (không dấu OK) → controller, ma_ct, menu_path, trang aspx, file controller trên đĩa, dmct (bảng PH/CT) — thay cho tự query command/wcommand/dmct.",
        ),
    ] = "summary",
    object_name: Annotated[
        str,
        Field(
            default="",
            description="mode='search': LIKE pattern trên tên object (vd 'zc_Create%', '%SttRec%').",
        ),
    ] = "",
    references: Annotated[
        str,
        Field(
            default="",
            description="mode='search': chuỗi literal cần có trong definition của object (vd 'fsdSttRecRef', 'so_hc'). Parameterized, an toàn với %/' /--.",
        ),
    ] = "",
    object_types: Annotated[
        str,
        Field(
            default="P,FN,IF,TF,V,TR",
            description="mode='search': lọc loại object, CSV whitelist P,FN,IF,TF,V,TR,U (U=user TABLE — chỉ tìm theo tên, không có definition cho references; mặc định KHÔNG gồm bảng).",
        ),
    ] = "P,FN,IF,TF,V,TR",
    include_snippet: Annotated[
        bool,
        Field(
            default=True,
            description="mode='search': trả matched_lines[] = các dòng definition chứa references (mặc định True).",
        ),
    ] = True,
    max_results: Annotated[
        int,
        Field(
            default=50,
            description="mode='search': giới hạn số object trả về (mặc định 50, quá giới hạn → truncated=true).",
        ),
    ] = 50,
    max_lines_per_object: Annotated[
        int,
        Field(
            default=10,
            description="mode='search': cap số matched_lines mỗi object (mặc định 10).",
        ),
    ] = 10,
    schema: Annotated[
        str,
        Field(
            default="dbo",
            description="Schema mặc định nếu object không có tiền tố schema (mặc định 'dbo').",
        ),
    ] = "dbo",
    max_depth: Annotated[
        int,
        Field(
            default=1,
            ge=0,
            le=3,
            description="Độ sâu đệ quy call graph cho business object (0-3). Mặc định=1. View và Infra mặc định depth=0.",
        ),
    ] = 1,
    max_objects: Annotated[
        int,
        Field(
            default=30,
            ge=1,
            le=50,
            description="Giới hạn số lượng object fetch tối đa trong 1 request đệ quy (mặc định=30).",
        ),
    ] = 30,
    expand: Annotated[
        list[str] | None,
        Field(
            default=None,
            description="Danh sách infra object cần bung thêm 1 cấp (override depth 0), vd: ['FastBusiness$Balance$BContract'].",
        ),
    ] = None,
    exclude_like: Annotated[
        list[str] | None,
        Field(
            default=None,
            description="Danh sách regex pattern loại trừ khỏi đệ quy call graph (mặc định loại FastBusiness$%, ff_%, fsd_%).",
        ),
    ] = None,
    include_called_by: Annotated[
        bool,
        Field(
            default=False,
            description="Có truy vấn danh sách object gọi tới object này không (inbound references).",
        ),
    ] = False,
    keywords: Annotated[
        list[str] | None,
        Field(
            default=None,
            description="mode='snippet': Danh sách từ khóa để trích xuất khối code (vd: ['tl_th', '@Status', 'ctdmku', 'WHILE']).",
        ),
    ] = None,
    zones: Annotated[
        list[str] | None,
        Field(
            default=None,
            description="mode='snippet': Danh sách vùng cấu trúc cần lấy: 'header', 'params', 'key_filter', 'cursor', 'processing', 'result_set', 'pivot'.",
        ),
    ] = None,
    max_snippet_lines: Annotated[
        int,
        Field(
            default=120,
            ge=10,
            le=500,
            description="Giới hạn số dòng tối đa cho mode snippet (mặc định 120 dòng).",
        ),
    ] = 120,
    max_full_chars: Annotated[
        int,
        Field(
            default=50000,
            ge=1000,
            le=200000,
            description="Giới hạn số ký tự tối đa cho mode full (mặc định 50,000 ký tự).",
        ),
    ] = 50000,
    use_cache: Annotated[
        bool,
        Field(
            default=True,
            description="Có sử dụng cache in-memory thread-safe không (mặc định True).",
        ),
    ] = True,
) -> str:
    """Chạy SQL trên SQL Server — tự resolve connection từ file_path (Web.config).

query_type:
- 0: tên object (bảng hoặc proc/view/function)
  * Bảng (USER_TABLE): lấy toàn bộ Script tạo Table/Index/Constraint (CREATE TABLE, CREATE INDEX, CONSTRAINT). AI TUYỆT ĐỐI KHÔNG dùng type=1 để tự viết SQL tra cứu index của bảng nữa.
  * Stored Procedure / Function / View (Tích hợp summary_object): Phân tích cú pháp AST ANTLR4 — trả tóm tắt JSON cực gọn thay vì sp_helptext dài dòng (tiết kiệm token). Hỗ trợ:
    + mode='summary' (mặc định): biết params, tables, calls, signals, complexity.
    + mode='snippet': trích xuất block code theo keywords hoặc zones.
    + mode='full': trả full source code.
- 1: SQL ngắn inline (mặc định)
- 2: path file .sql — dùng cho script dài (tiết kiệm token)
- 3: path file .sql — check syntax qua SET PARSEONLY (chỉ parse, KHÔNG execute — chạy trước khi deploy script; báo MỌI lỗi kèm line_start = dòng file gốc). Lưu ý: parse-only không check tên bảng/cột tồn tại.

mode='search': tìm DB object (proc/view/func/trigger; thêm bảng với object_types='U') theo tên hoặc theo nội dung — trả lời "object nào đang dùng bảng/field X" hoặc "bảng nào tên dạng m81$%" mà không cần tự viết query sys.objects/sys.sql_modules. Cần ít nhất object_name hoặc references; kết quả gồm objects[] (name/schema/type/modify_date/has_definition) + matched_lines[] (dòng chứa references). Xem tiếp object nào → dùng mode summary/snippet/full với query_type=0.

mode='lookup': tra chức năng/menu — query = mã CT | controller | menu_id | cụm tiêu đề (không dấu OK). Trả functions[] (controller, ma_ct, title, type, page, menu_path, files/encrypted_only trên đĩa) + vouchers[] (dmct: ten_ct, m_phdbf, m_ctdbf). KHÔNG tự viết SELECT trên command/wcommand/dmct/functions (hay sai tên cột). Tự đọc cả DB sys + app, bỏ qua db_type.

db_type: app (mặc định) hoặc sys."""
    try:
        resolved_path = resolve_any_path(file_path)
        if not resolved_path.ok:
            err = dict(resolved_path.error or {"success": False})
            err.setdefault("project_root", resolved_path.project_root)
            err.setdefault("resolved_via", resolved_path.resolved_via)
            return json.dumps(err, indent=2, ensure_ascii=False)
        if not resolved_path.project_root:
            return json.dumps(
                {
                    "success": False,
                    "error_code": "no_project_root",
                    "input": file_path,
                    "resolved_path": resolved_path.abs_path,
                    "project_root": None,
                    "resolved_via": resolved_path.resolved_via,
                    "message": (
                        "Path tồn tại nhưng không xác định được project root FBO "
                        "(không có App_Data/Web.config ở ancestors)."
                    ),
                    "known_projects": known_projects(),
                },
                indent=2,
                ensure_ascii=False,
            )
        result = query_database(
            file_path=resolved_path.abs_path,
            query=query,
            db_type=db_type,
            max_rows=max_rows,
            query_type=query_type,
            mode=mode,
            schema=schema,
            max_depth=max_depth,
            max_objects=max_objects,
            expand=expand,
            exclude_like=exclude_like,
            include_called_by=include_called_by,
            keywords=keywords,
            zones=zones,
            max_snippet_lines=max_snippet_lines,
            max_full_chars=max_full_chars,
            use_cache=use_cache,
            object_name=object_name,
            references=references,
            object_types=object_types,
            include_snippet=include_snippet,
            max_results=max_results,
            max_lines_per_object=max_lines_per_object,
        )
        # Sticky context visibility — echo project/via + cảnh báo khi context trôi
        if isinstance(result, dict):
            result.setdefault("project_root", resolved_path.project_root)
            result["resolved_via"] = resolved_path.resolved_via
            _warn = project_switch_message(
                resolved_path.switched_from, resolved_path.project_root
            )
            if _warn:
                _w = result.setdefault("warnings", [])
                if isinstance(_w, list):
                    _w.append(_warn)
        return format_query_result(result)
    except Exception as e:
        logger.error(f"query_database execution error: {e}")
        return format_execution_error("query_database", e)


# ============================================================================
# TOOL 2: get_xml_entities
# ============================================================================
@_maybe_tool(
    "get_xml_entities",
    annotations=ToolAnnotations(readOnlyHint=True),
)
def get_xml_entities_tool(
    file_path: Annotated[
        str,
        Field(description="Đường dẫn file XML (.xml, .f, ...)"),
    ],
    entities: Annotated[
        list[str] | None,
        Field(default=None, description="Danh sách tên entity (vd: XMLWhenVoucherInit, ListField) - Không bắt buộc khi mode='list'"),
    ] = None,
    mode: Annotated[
        Literal["content", "path", "list", "checking"],
        Field(default="content", description="content (nội dung), path (vị trí), list (liệt kê), hoặc checking (check entity)"),
    ] = "content",
    source_roots: Annotated[
        list[str] | None,
        Field(default=None, description="Danh sách project root NGUỒN (abs path, UNC ok) — chỉ dùng với mode='checking': file/entity thiếu ở đây nhưng có sẵn ở source. Optional."),
    ] = None,
) -> str:
    """Đọc XML entity từ file_path.
Chưa biết tên entity → mode='list'. mode='content'/'path' bắt buộc truyền entities (nếu content thiếu entities sẽ tự chuyển sang list).
mode:
- content: lấy nội dung entity (cần truyền entities)
- path: vị trí khai báo file:line (cần truyền entities)
- list: liệt kê toàn bộ ENTITY trong DOCTYPE (dùng khi chưa biết tên entity, không cần truyền entities). Mặc định mode=list chỉ trả về các entity loại 'general' được khai báo trực tiếp trong file.
- checking: kiểm tra entity — &name; dùng mà chưa khai báo + SYSTEM entity trỏ file thiếu (kèm gợi ý source nếu truyền source_roots).

CHÚ Ý QUAN TRỌNG: Nếu file XML cần đọc không tồn tại, KHÔNG ĐƯỢC tự ý tạo mới hay sinh file này. Hãy thông báo ngay cho người dùng và chờ chỉ thị."""
    try:
        result = get_xml_entities(
            file_path,
            entities,
            mode=mode,
            force_reload=False,
            list_all=False,
            source_roots=source_roots,
        )
        return format_entity_result(result)
    except Exception as e:
        logger.error(f"get_xml_entities execution error: {e}")
        return format_execution_error("get_xml_entities", e)


# ============================================================================
# TOOL 3: read_local_file
# ============================================================================
@_maybe_tool(
    "read_local_file",
    annotations=ToolAnnotations(readOnlyHint=True),
)
def read_local_file_tool(
    file_path: Annotated[
        str,
        Field(description="Path BẤT KỲ — relative ('Dir/CPTran.xml', 'ClientScript/jAjax.js') hoặc absolute (local/UNC). MCP tự resolve qua project đang làm (sticky context) — không cần khai báo project sau call abs đầu tiên."),
    ],
    reference_file: Annotated[
        str,
        Field(
            default="",
            description="Đường dẫn ABSOLUTE tới 1 file trong project FBO — CHỈ là optional override khi làm nhiều project xen kẽ hoặc call đầu tiên chưa có path abs nào. Relative path tự resolve qua sticky context.",
        ),
    ] = "",
    read_option: Annotated[
        Literal[1, 2, 3, 4],
        Field(
            default=3,
            description=(
                "3: summary_xml (MẶC ĐỊNH / ƯU TIÊN GỌI ĐẦU TIÊN) — Trả về JSON tóm tắt cấu trúc cực gọn (hàm JS, bảng/views/procs SQL, kiểu field, lookup, onchange) giúp nắm bắt cấu trúc với chi phí token tối thiểu. CHỈ áp dụng cho file .xml trực thuộc thư mục Dir, Grid, Filter (vd Dir/a.xml); tự động chuyển về option 1 (raw) nếu không phải .xml trong Dir/Grid/Filter (vd .sql, .js, Report, Templates, Dir/A/a.xml,...). "
                "2: flat — Đọc toàn bộ XML sau khi resolve entities/includes (CHỈ DÙNG khi cần xem chi tiết từng dòng code để sửa file). "
                "1: raw — Đọc nội dung file gốc chưa resolve. "
                "4: suggest_edit — READ-ONLY gợi ý str_replace: locate vùng bằng symbol/block/start_line+end_line/old_string, trả old_string exact + physical_file (kể cả trong entity .ent) + diff_preview + post_edit_check. Dùng edits[] cho batch nhiều edit 1 file."
            ),
        ),
    ] = 3,
    start_line: Annotated[
        int,
        Field(default=0, description="Snippet mode: dòng bắt đầu (1-based) trên nội dung RAW. Khi truyền bất kỳ param snippet nào (start_line/end_line/symbol/block) tool trả JSON snippet thay vì dump."),
    ] = 0,
    end_line: Annotated[
        int,
        Field(default=0, description="Snippet mode: dòng kết thúc (inclusive); 0 = tới cuối file."),
    ] = 0,
    symbol: Annotated[
        str,
        Field(default="", description="Snippet mode: tên function JS cần trích (vd 'open$CreateVoucher'). Controller XML → trích trên flat view kèm origin=file|entity. Ưu tiên hơn start_line/end_line."),
    ] = "",
    block: Annotated[
        str,
        Field(default="", description="Snippet mode: selector khối SQL/XML trên controller — 'action:<id>' (vd action:GetCreatedVoucher), 'command:<event>' (vd command:Showing), 'field:<name>', 'query:<n>'."),
    ] = "",
    context_lines: Annotated[
        int,
        Field(default=0, description="Snippet mode: số dòng pad trước/sau vùng match (mặc định 0)."),
    ] = 0,
    line_numbers: Annotated[
        bool,
        Field(default=True, description="Snippet mode: prefix 'NNN|' cho từ dòng trong text (mặc định True)."),
    ] = True,
    old_string: Annotated[
        str,
        Field(default="", description="read_option=4: cách locate thứ 4 — truyền thẳng anchor text, server kiểm tra tồn tại/unique (kể cả trong entity .ent)."),
    ] = "",
    new_string: Annotated[
        str,
        Field(default="", description="read_option=4: code thay thế agent định ghi. Rỗng → chỉ trả location + old_string (không diff/validate)."),
    ] = "",
    edits: Annotated[
        Optional[List[Dict[str, Any]]],
        Field(default=None, description="read_option=4 batch: list edit [{'old_string|symbol|block|start_line+end_line', 'new_string'}] — apply tuần tự trên buffer in-memory (edit sau được khớp text do edit trước tạo), trả 1 diff tổng + 1 post_edit_check. Không truyền cùng selector top-level."),
    ] = None,
    max_expand: Annotated[
        int,
        Field(default=10, description="read_option=4: số dòng context tối đa tự mở rộng để old_string unique (mặc định 10)."),
    ] = 10,
    max_line_chars: Annotated[
        int,
        Field(default=2000, description="Snippet mode: dòng dài hơn giới hạn này (file minified) → trả cửa sổ ±500 ký tự quanh match kèm line_truncated (mặc định 2000)."),
    ] = 2000,
) -> str:
    """Đọc trực tiếp nội dung file controller FBO từ ổ cứng (đảm bảo dữ liệu mới nhất, không bị cache).

QUY TRÌNH AGENT (TIẾT KIỆM TOKEN):
1) BƯỚC 1 (MẶC ĐỊNH): Dùng read_option=3 (summary_xml) cho các file .xml trong Dir, Grid, Filter để nắm bản đồ controller (danh sách hàm JS, bảng/view SQL, fields lookup/onchange) với chi phí token cực thấp. Lưu ý: nếu file không phải .xml trực thuộc Dir, Grid, Filter (vd .sql, .js, Report, Templates, Dir/A/a.xml), tool sẽ tự động fallback sang read_option=1 (raw).
2) BƯỚC 2: Khi ĐÃ BIẾT hàm/khối cần sửa → dùng SNIPPET thay vì dump full: symbol='<tên hàm JS>' hoặc block='action:<id>'/'command:<event>'/'field:<name>' (trích trên flat view, kèm origin + warning nếu code nằm trong entity/include — số dòng flat KHÔNG dùng để str_replace file raw) hoặc start_line/end_line (cắt trên raw). symbol cũng hoạt động trên file thường (.js/.aspx/.html/.cshtml — generic JS extractor, view=raw). CHỈ gọi read_option=2 (flat full) khi snippet không đủ.
3) BƯỚC 3: get_xml_entities chỉ khi cần tra cứu vị trí file DTD/Entity chưa flat (vd origin=entity ở bước 2).
4) BƯỚC 4 (SỬA FILE): read_option=4 (suggest_edit) — truyền selector (symbol/block/start_line+end_line/old_string) + new_string → nhận old_string EXACT + physical_file + diff_preview + post_edit_check rồi tự StrReplace. Nhiều edit 1 file → edits[].
5) Sau khi sửa file bằng editor (Write/StrReplace), gọi lại read_option=3 để kiểm tra js.parse_status / sql.parse_status trước khi báo user.

PATH: truyền bất kỳ — abs file/dir hay relative ('Dir/SOTran.xml', 'ClientScript/jAjax.js'); MCP tự resolve qua sticky project context.

MULTI-PROJECT: Làm 2 project xen kẽ → truyền abs path hoặc reference_file để pin project; sticky context theo call abs gần nhất (response luôn kèm project_root/resolved_via để kiểm tra).

CHÚ Ý QUAN TRỌNG: Nếu file cần đọc không tồn tại, KHÔNG ĐƯỢC tự ý tạo mới hay sinh file này. Hãy thông báo ngay cho người dùng và chờ chỉ thị."""
    try:
        return mcp_read_local_file(
            file_path,
            reference_file,
            read_option,
            start_line=start_line,
            end_line=end_line,
            symbol=symbol,
            block=block,
            context_lines=context_lines,
            line_numbers=line_numbers,
            old_string=old_string,
            new_string=new_string,
            edits=edits,
            max_expand=max_expand,
            max_line_chars=max_line_chars,
        )
    except Exception as e:
        logger.error(f"read_local_file execution error: {e}")
        return format_execution_error("read_local_file", e)


# ============================================================================
# TOOL 5: search_qlyc
# ============================================================================
@_maybe_tool(
    "search_qlyc",
    annotations=ToolAnnotations(readOnlyHint=True),
)
def search_qlyc_tool(
    query: Annotated[
        str,
        Field(default="", description="Câu tìm kiếm đã được agent chuẩn hóa từ ý user (ngắn, rõ nghiệp vụ/chức năng cần tra lịch sử). Có thể truyền rỗng '' nếu muốn tìm chính xác theo fcode1 / ma_da. Đổi query chỉ sau khi đã lật hết trang của query hiện tại; tối đa 3 cách diễn đạt mỗi lượt (xem description tool)."),
    ] = "",
    fcode1: Annotated[
        str | None,
        Field(default=None, description="Mã yêu cầu (ID) của ticket cần tìm kiếm (VD: YC00123). Dùng để tìm chính xác một ticket."),
    ] = None,
    ma_da: Annotated[
        str | None,
        Field(default=None, description="Filter đúng mã dự án. CHỈ truyền khi user yêu cầu lọc theo dự án; không thì bỏ trống / không gửi để search toàn bộ dự án."),
    ] = None,
    bp_lt: Annotated[
        str | None,
        Field(default=None, description="Filter bộ phận LT (vd. FSD). CHỈ truyền khi user yêu cầu lọc theo bộ phận; không thì bỏ trống / không gửi để search mọi bộ phận."),
    ] = None,
    page: Annotated[
        int,
        Field(default=1, description="Số trang (từ 1). Lần đầu dùng 1; nếu chưa thấy kết quả liên quan thì tăng page đến hết total_pages trước khi đổi query."),
    ] = 1,
    page_size: Annotated[
        int,
        Field(default=20, description="Số item mỗi trang (1…50). Mặc định 20."),
    ] = 20,
    max_total: Annotated[
        int,
        Field(default=100, description="Cửa sổ xếp hạng tối đa sau search (1…100). Mặc định 100 — dùng để biết còn bao nhiêu trang (total_pages)."),
    ] = 100,
) -> str:
    """Tra cứu lịch sử yêu cầu (UR/ticket) đã từng làm — dùng khi user hỏi kiểu: trước đây có yêu cầu / chức năng ABC chưa? dự án này từng làm gì liên quan X?

Agent tự phân tích câu hỏi user → chuẩn hóa thành query ngắn gọn (tiếng Việt, nêu đúng nghiệp vụ/chức năng) rồi gọi tool.
Kết quả gồm fcode1, ma_da, noi_dung, score, page, total_pages… để agent đọc và trả lời có/không + dẫn chứng.

Lưu ý: Nếu bạn chỉ muốn tra cứu chính xác một hoặc nhiều vé theo Mã yêu cầu / Mã dự án mà không cần tìm theo từ khóa ngữ nghĩa, bạn hãy truyền tham số query bằng chuỗi rỗng "" và điền giá trị vào fcode1 hoặc ma_da. Hành động này sẽ giúp API lấy dữ liệu ngay lập tức (Bypass AI) siêu nhanh!

Quy trình bắt buộc khi chưa thấy yêu cầu liên quan:
1) Giữ nguyên query — tăng page lần lượt (page=2, 3, …) đến hết total_pages / trang cuối. Không bỏ qua trang.
2) Hết trang mà vẫn không thấy → mới đổi cách diễn đạt query (từ đồng nghĩa, bỏ từ thừa, nêu chức năng cụ thể hơn) rồi lặp lại bước 1 với query mới.
3) Tối đa 3 lần đổi query (3 cách diễn đạt) trong một lượt trả lời user. CẤM tự ý thử quá 3 lần.
4) Sau 3 lần vẫn không thấy → dừng, báo user rõ đã thử những query nào + đã lật trang ra sao; để user xem và quyết định. Chỉ khi user yêu cầu tìm lại thì mới search tiếp — và lại tối đa 3 lần đổi query (mỗi lần vẫn lật hết trang trước khi đổi query)."""
    try:
        cfg = get_config()
        rag_config = cfg.get("rag_qlyc") or {}
        default_bp_lt = rag_config.get("bp_lt")
        if default_bp_lt is None:
            default_bp_lt = ""

        resolved_bp_lt = default_bp_lt if bp_lt is None else bp_lt

        result = search_qlyc(
            query=query,
            fcode1=fcode1,
            ma_da=ma_da,
            bp_lt=resolved_bp_lt,
            page=page,
            page_size=page_size,
            max_total=max_total,
            config=rag_config,
        )
        return format_search_result(result)
    except Exception as e:
        logger.error(f"search_qlyc execution error: {e}")
        return format_execution_error("search_qlyc", e)


# ============================================================================
# TOOL 5: clone_things
# ============================================================================
@_maybe_tool("clone_things")
def clone_things_tool(
    object: Annotated[
        str,
        Field(
            description="type=0/1: tên SQL, danh sách tên SQL (phân cách ',' ';' hoặc newline — clone/paste nhiều object 1 call) hoặc đường dẫn file .xml controller để seed; type=3: đường dẫn relative, danh sách path, glob (*, ?), hoặc preset ('mail'); type=3 hỗ trợ mapping SRC->DST: DST literal = tên mới (không '/' -> cùng folder; có '/' -> relative target root; trailing '/' = folder đích); rl(s|e,N,V) / rl(FROM,TO) rename pattern trên tên không đuôi, rlx(...) trên full basename; suite:Old->New đổi tên cả bộ controller; type=5: không bắt buộc (bỏ qua — tên file temp theo project); type=6: 'saveas:<ctrl|title>-><new_ctrl>' (vd saveas:zclctt->zcbcdt hoặc saveas:title:Báo cáo lưu chuyển tiền tệ->zcbcdt)"
        ),
    ],
    project_source: Annotated[
        str,
        Field(
            description="Đường dẫn tuyệt đối (absolute path) tới project nguồn (chứa Web.config hoặc App_Data)"
        ),
    ],
    project_target: Annotated[
        str,
        Field(
            default="",
            description="Đường dẫn tuyệt đối (absolute path) tới project đích (bắt buộc khi type=0; type=1 và type=3 được để trống = clone trong cùng project_source đi kèm -> rename)",
        ),
    ] = "",
    type: Annotated[
        int,
        Field(
            default=0,
            description="Loại clone: 0=SQL clone giữa 2 project (mặc định), 1=paste-for-edit (xuất object từ source ra .sql dạng ALTER để chỉnh sửa trực tiếp), 2=clone data (DELETE FROM + INSERT INTO từng dòng của table theo where — cần table + where), 3=copy file bất kỳ từ project_source sang project_target, 5=tạo file .sql temp rỗng (UTF-8 BOM) trong sql_temp_folder để viết script tay — chỉ cần project_source, 6=save-as chức năng có sẵn: object='saveas:<ctrl|title>-><new_ctrl>' clone suite file + export proc ra .sql temp",
        ),
    ] = 0,
    path_to_pasted: Annotated[
        str,
        Field(
            default="",
            description="Đường dẫn file .sql để append; để trống sẽ tự tạo file temp và mở lên editor. type=5: truyền để chỉ định file cụ thể thay vì auto-temp",
        ),
    ] = "",
    table: Annotated[
        str,
        Field(
            default="",
            description="type=2 (clone data): tên bảng cần lấy data, vd 'dmmagd' hoặc 'dbo.dmmagd'. Khi truyền table (kèm where) → chạy data clone bất kể type, tham số object không bắt buộc.",
        ),
    ] = "",
    where: Annotated[
        str,
        Field(
            default="",
            description="type=2 (clone data): điều kiện lọc dòng, vd \"ma_ct = 'DDV'\" (không cần chữ WHERE). Bắt buộc khi truyền table — script sinh DELETE FROM <table> WHERE <where> rồi INSERT INTO từng dòng.",
        ),
    ] = "",
    mode_get: Annotated[
        str,
        Field(
            default="proc",
            description="Chỉ dùng khi type=1 và object là file XML: lọc loại object khi lấy seed ('proc', 'func', 'view', 'table', 'full' hoặc kết hợp 'proc,table'). Mặc định 'proc'.",
        ),
    ] = "proc",
    mode_recursion: Annotated[
        str,
        Field(
            default="0",
            description="Chỉ dùng khi type=1: '0'=không đệ quy dependency (mặc định), '1'=đệ quy lấy dependency con từ source.",
        ),
    ] = "0",
    mode_read: Annotated[
        int,
        Field(
            default=1,
            description="Chỉ dùng khi type=1: 1=summary/analyze không ghi file (mặc định), 0=ghi file .sql để sửa (paste-for-edit), 3=trả full definition trong JSON (tối đa 3 object, recursion=0). Type=0,3 bỏ qua.",
        ),
    ] = 1,
    execute: Annotated[
        bool,
        Field(
            default=False,
            description="Chỉ dùng khi type=3: false=dry-run chỉ lên danh sách planned (mặc định); true=thực hiện copy file qua shutil.copy2.",
        ),
    ] = False,
    overwrite: Annotated[
        bool,
        Field(
            default=False,
            description="Chỉ dùng khi type=3: false=không ghi đè file đã có trên target (mặc định); true=cho phép ghi đè sau khi user xác nhận.",
        ),
    ] = False,
    confirm_overwrite: Annotated[
        bool,
        Field(
            default=False,
            description="Chỉ dùng khi type=3: chốt chặn an toàn soft-gate. True=cho phép thực hiện ghi đè file đã có sau khi user đã đồng ý. Mặc định False.",
        ),
    ] = False,
    expand_dirs: Annotated[
        bool,
        Field(
            default=False,
            description="Chỉ dùng khi type=3: True=nếu object trỏ tới thư mục, tự động mở rộng quét các file con đệ quy (loại trừ *.f, *.xsd). Mặc định False.",
        ),
    ] = False,
    max_files: Annotated[
        int,
        Field(
            default=100,
            description="Chỉ dùng khi type=3: Giới hạn số file tối đa expand/copy (mặc định 100) để chống nuốt token và chặn copy nhầm.",
        ),
    ] = 100,
    copy_filter: Annotated[
        str,
        Field(
            default="",
            description="Chỉ dùng khi type=3: Bộ lọc khi copy: 'missing' (chỉ copy file thiếu trên target, mặc định khi overwrite=false), 'different' (chỉ copy file khác nội dung), 'all' (copy cả thiếu và có sẵn).",
        ),
    ] = "",
    list_presets: Annotated[
        bool,
        Field(
            default=False,
            description="Chỉ dùng khi type=3: True=liệt kê danh sách presets có sẵn (mail, ajax...). Mặc định False.",
        ),
    ] = False,
    planned_sample_size: Annotated[
        int,
        Field(
            default=10,
            description="Chỉ dùng khi type=3: Số phần tử planned[] tối đa hiển thị mẫu khi vượt quá max_files (truncated=True). Mặc định 10.",
        ),
    ] = 10,
    new_name: Annotated[
        str,
        Field(
            default="",
            description="Chỉ dùng khi type=4 (template paste): tên controller mới thay token {new} trong tên file + nội dung, vd 'zccnsldkbctdo'. Bắt buộc khi paste; object='?' để list template có sẵn.",
        ),
    ] = "",
    page: Annotated[
        str,
        Field(
            default="",
            description="SP30+: truyền dòng <page id=\"..\" v=\"..\" e=\"..\" controller=\"..\" template=\"..\"/> → tool nhét vào block <!--Customize--> của App_Data/PageMetadata.xml (tự tạo block nếu thiếu). object trống → chỉ đăng ký page. Thiếu template → tự gợi ý theo khuôn fragment + controller cùng họ. Dùng khi thêm menu mới / đăng ký trang cho chức năng.",
        ),
    ] = "",
    open_file: Annotated[
        bool,
        Field(
            default=False,
            description="Mở file .sql kết quả trên editor sau khi ghi. Mặc định false — agent KHÔNG truyền (không bật editor, chỉ trả path); chỉ truyền true khi user yêu cầu xem file ngay trên editor. File luôn mở vào cửa sổ editor đang có (reuse-window hoặc đúng cửa sổ workspace chứa project), không tạo cửa sổ mới.",
        ),
    ] = False,
) -> str:
    """
    BƯỚC 1 BẮT BUỘC khi cần clone object SQL giữa 2 dự án FBO hoặc lấy object ra chỉnh sửa hoặc copy file:

    1) type=0 (SQL clone giữa 2 dự án):
       - Kiểm tra Target-first, đệ quy dependency và xuất toàn bộ script thiếu vào file .sql temp.
       - Tự động resolve và quét cả hai Database (App DB và Sys DB theo Web.config) cho cả Source và Target.
    2) type=1 (paste-for-edit / analyze):
       - mode_read=1 (mặc định): Phân tích dependency con/cha (child_*/parent_*), phát hiện mã hóa mà KHÔNG ghi file .sql.
       - mode_read=0: Lấy object từ project_source ra file .sql dưới dạng ALTER (proc/func/view) hoặc CREATE (table) để chỉnh sửa trực tiếp (có line_start, line_end).
       - mode_read=3: Trả full SQL body trong JSON analyzed[].definition (tối đa 3 object, mode_recursion=0).
       - object có thể là tên SQL, danh sách tên SQL, hoặc đường dẫn file .xml controller (hỗ trợ mode_get để lọc proc/table/view/func và mode_recursion=1 để đệ quy dependency).
       - project_target được phép để trống. Không deploy lên database.
    3) type=3 (copy file giữa 2 dự án hoặc trong cùng dự án):
       - Copy file bất kỳ (relative path, list, glob, preset 'mail', 'ajax') từ project_source sang project_target.
       - Hỗ trợ mapping SRC->DST: DST literal (không '/' = sibling cùng folder, có '/' = relative root_target, trailing '/' = folder đích).
       - Rename pattern: rl(s|e, N, VALUE) hoặc rl(FROM, TO) trên tên không đuôi (giữ ext), rlx(...) trên full basename.
       - suite:Old->New: clone và đổi tên cả bộ controller.
       - project_target được để trống = clone trong cùng project_source (đi kèm -> rename).
       - execute=False (mặc định): dry-run, không ghi đĩa.
       - execute=True: chỉ copy file chưa có trên target (overwrite=False mặc định).
       - confirm_overwrite=True: cần thiết kèm overwrite=True để ghi đè file có sẵn.
       - expand_dirs=True: mở rộng thư mục quét file con.
       - list_presets=True: xem các presets đăng ký.
    4) type=2 (clone data — kéo dòng dữ liệu ra .sql để sửa/F5):
       - Truyền table + where (vd. table='dmmagd', where="ma_ct = 'DDV'"); object không bắt buộc.
       - Sinh script: DELETE FROM <table> WHERE <where> + INSERT INTO <table>([cols]) VALUES(...) cho từng dòng khớp.
       - Data lấy từ DB của project_source (tự dò app/sys); file .sql có USE đúng DB. User tự sửa giá trị rồi F5.
       - Tự bỏ cột computed/timestamp; có identity → bọc SET IDENTITY_INSERT ON/OFF.
       - Giới hạn dòng: clone_things.data_max_rows (mặc định 1000), vượt → truncated.
    5) type=4 (template paste — dựng màn hình mới từ mẫu đóng gói sẵn):
       - object='tên template' (vd 'category_1_key' — danh mục 1 khóa + import), object='?' để list.
       - new_name='tên controller mới' (bắt buộc khi paste) — đổi tên file + rewrite token bên trong (controller/table/view) theo manifest.
       - project_target = abs path project đích; execute=False (mặc định) = dry-run.
    6) type=5 (new sql file — tạo .sql rỗng đúng chỗ để viết script tay):
       - Chỉ cần project_source (abs path project); object không bắt buộc.
       - Tạo file {project}.sql rỗng (UTF-8 BOM) trong clone_things.sql_temp_folder, suffix (2),(3) nếu trùng; mở editor.
       - Dùng khi cần viết SQL ra file (proc/script mới cho user F5) — TUYỆT ĐỐI không tạo .sql trong workspace/project.
    7) type=6 (save-as — clone chức năng có sẵn làm khung cho chức năng mới):
       - object='saveas:<src>-><new_ctrl>'; src = ctrl:<tên controller> | title:<tiêu đề chức năng> | tên controller trần (vd 'saveas:zclctt->zcbcdt', 'saveas:title:Báo cáo lưu chuyển tiền tệ->zcbcdt').
       - Title resolve bằng cách quét <title v> trên disk; match nhiều controller → trả candidates để hỏi user, không auto-pick.
       - Clone toàn bộ suite file (Filter/Grid/Dir/Report/Lookup/Query/Include/Main aspx...; đích SP30+ không có Main/*.aspx — thay bằng dòng <page> nhét vào block <!--Customize--> của App_Data/PageMetadata.xml, tự nhân bản kèm tinyv/tinye của khuôn; grid truy ngược Query* tự khai vào Grid/Config/Aggregation.q) đổi tên sang new_ctrl — delegate type=3 nên execute=False = dry-run mặc định, overwrite cần confirm_overwrite.
       - Extract proc từ XML nguồn → export ALTER ra 1 file .sql temp; KHÔNG tự đổi tên object — agent đổi tên trong file theo tên user gửi, sửa <title v> + đăng ký menu, rồi mới sửa theo yêu cầu UR.
    8) Param page (đăng ký trang SP30+ độc lập hoặc kèm clone):
       - Truyền dòng <page id=".." v=".." e=".." controller=".." template=".."/> qua param page → tool nhét vào block <!--Customize--> ... <!--End Customize--> của App_Data/PageMetadata.xml (tự tạo block trước </pages> nếu thiếu).
       - object trống → chỉ đăng ký page (đăng ký menu mới cho chức năng có sẵn); kèm object → chạy sau flow chính.
       - Thiếu template → tool tự gợi ý theo feature khuôn Fragments + tần suất template của controller cùng họ trên project đích; kiểm tra page_param.suggested_template/candidates.
       - Idempotent: id trùng → id_exists, controller đã có page → controller_exists, fragment thiếu → template_missing.
    """
    try:
        cfg = get_config()
        result = clone_things(
            object=object,
            project_source=project_source,
            project_target=project_target,
            type=type,
            path_to_pasted=path_to_pasted,
            mode_get=mode_get,
            mode_recursion=mode_recursion,
            mode_read=mode_read,
            execute=execute,
            overwrite=overwrite,
            confirm_overwrite=confirm_overwrite,
            expand_dirs=expand_dirs,
            max_files=max_files,
            copy_filter=copy_filter,
            list_presets=list_presets,
            planned_sample_size=planned_sample_size,
            table=table,
            where=where,
            new_name=new_name,
            page=page,
            open_file=open_file,
            config=cfg,
        )
        return format_clone_result(result)
    except Exception as e:
        logger.error(f"clone_things execution error: {e}")
        return format_execution_error("clone_things", e)


# ============================================================================
# TOOL 6: compare_things
# ============================================================================
@_maybe_tool(
    "compare_things",
    annotations=ToolAnnotations(readOnlyHint=True),
)
async def compare_things_tool(
    kind: Annotated[
        str,
        Field(
            description="Loại so sánh: 'file' (so 2 file bất kỳ trừ .f, .xsd) | 'folder' (quét thư mục trừ .f, .xsd) | 'xml' (tiện ích relative Controllers/ XML) | 'sql' | 'table'"
        ),
    ],
    project_source: Annotated[
        str,
        Field(
            default="",
            description="Đường dẫn tuyệt đối (absolute path) tới project nguồn (bắt buộc với kind='sql', 'table', 'xml')",
        ),
    ] = "",
    project_target: Annotated[
        str,
        Field(
            default="",
            description="Đường dẫn tuyệt đối (absolute path) tới project đích (bắt buộc với kind='sql', 'table', 'xml')",
        ),
    ] = "",
    object: Annotated[
        str,
        Field(
            default="",
            description="Tên SQL / danh sách tên SQL / relative XML path(s) dưới Controllers/ (phân cách bởi dấu phẩy hoặc chấm phẩy). Lưu ý: file .ent/.txt hãy dùng kind='file' hoặc kind='folder'",
        ),
    ] = "",
    seed: Annotated[
        str,
        Field(
            default="",
            description="Từ khóa tìm kiếm candidate: 'sql' (tìm proc/func/view); 'xml' (quét tìm file XML dưới Controllers/ khi chưa biết path cụ thể); 'folder' (lọc file theo tên/relative path chứa từ khóa, kết hợp include_glob).",
        ),
    ] = "",
    seed_mode: Annotated[
        str,
        Field(
            default="contains",
            description="Chỉ dùng với kind='folder' (+ inventory): cách khớp seed — 'contains' (mặc định, chuỗi con), 'prefix' (tiền tố basename/stem), 'token' (ranh giới từ). Seed token < 4 ký tự sẽ có warning seed_token_short.",
        ),
    ] = "contains",
    db_type: Annotated[
        str,
        Field(
            default="app",
            description="Loại database: 'app' | 'sys' | 'both' (mặc định 'app')",
        ),
    ] = "app",
    mode: Annotated[
        str,
        Field(
            default="summary",
            description="Độ chi tiết trả về: 'summary' (mặc định có hunks line ranges + preview) | 'hunks' (thêm unified_diff) | 'body' (thêm context snippet quanh hunk)",
        ),
    ] = "summary",
    file_a: Annotated[
        str,
        Field(
            default="",
            description="Đường dẫn tuyệt đối file A trên đĩa (bắt buộc khi kind='file', hỗ trợ mọi đuôi text/config .ent, .txt, .sql, .xml, .js... TRỪ .f mã hóa và .xsd)",
        ),
    ] = "",
    file_b: Annotated[
        str,
        Field(
            default="",
            description="Đường dẫn tuyệt đối file B trên đĩa (bắt buộc khi kind='file', hỗ trợ mọi đuôi text/config .ent, .txt, .sql, .xml, .js... TRỪ .f mã hóa và .xsd)",
        ),
    ] = "",
    folder_a: Annotated[
        str,
        Field(
            default="",
            description="Đường dẫn thư mục A trên đĩa hoặc UNC (bắt buộc khi kind='folder', quét mọi file khớp glob trừ file .f mã hóa và .xsd)",
        ),
    ] = "",
    folder_b: Annotated[
        str,
        Field(
            default="",
            description="Đường dẫn thư mục B trên đĩa hoặc UNC (bắt buộc khi kind='folder', quét mọi file khớp glob trừ file .f mã hóa và .xsd)",
        ),
    ] = "",
    detail: Annotated[
        bool,
        Field(
            default=False,
            description="Chỉ dùng cho kind='folder': mặc định False (chỉ trả summary inventory tên file theo bucket, so bin/folder cực gọn); True (kèm compared[] chi tiết per-file). Với kind khác: giữ nguyên.",
        ),
    ] = False,
    detail_status: Annotated[
        str,
        Field(
            default="",
            description="Chỉ dùng khi kind='folder' và detail=True: lọc status xuất ra compared[] bằng danh sách CSV (ví dụ 'different_content' hoặc 'missing_on_b,different_content'). Rỗng = mọi status.",
        ),
    ] = "",
    include_compared: Annotated[
        Optional[bool],
        Field(
            default=None,
            description="Alias của detail (khi được truyền, giá trị này sẽ ghi đè detail).",
        ),
    ] = None,
    ignore_line_endings: Annotated[
        bool,
        Field(
            default=True,
            description="Bỏ qua khác biệt xuống dòng CRLF vs LF khi so sánh nội dung text (mặc định True)",
        ),
    ] = True,
    ignore_whitespace: Annotated[
        bool,
        Field(
            default=False,
            description="Bỏ qua khoảng trắng đầu/cuối mỗi dòng khi so sánh text (mặc định False)",
        ),
    ] = False,
    max_diff_lines: Annotated[
        int,
        Field(
            default=200,
            description="Giới hạn số dòng unified_diff hoặc preview (mặc định 200)",
        ),
    ] = 200,
    max_objects: Annotated[
        Optional[int],
        Field(
            default=None,
            description="Giới hạn số object/file chi tiết được trả về (mặc định 50 cho sql/table/xml, 200 cho folder)",
        ),
    ] = None,
    recursive: Annotated[
        bool,
        Field(
            default=True,
            description="Quét đệ quy thư mục con (chỉ dùng cho kind='folder', mặc định True)",
        ),
    ] = True,
    compare_content: Annotated[
        bool,
        Field(
            default=False,
            description="So sánh nội dung hash/hunks cho file trong folder (chỉ dùng cho kind='folder', mặc định False)",
        ),
    ] = False,
    hash_max_bytes: Annotated[
        int,
        Field(
            default=1048576,
            description="Kích thước tối đa của file để tính hash khi compare_content=True (mặc định 1MB)",
        ),
    ] = 1048576,
    include_glob: Annotated[
        str,
        Field(
            default="*",
            description="Pattern lọc file trong folder, ví dụ '*.dll' (mặc định '*')",
        ),
    ] = "*",
    exclude_glob: Annotated[
        str,
        Field(
            default="",
            description="Pattern loại trừ file trong folder, ví dụ '*.pdb' (mặc định '')",
        ),
    ] = "",
    name_compare: Annotated[
        str,
        Field(
            default="case_insensitive",
            description="So sánh tên file relative: 'case_insensitive' hoặc 'case_sensitive'",
        ),
    ] = "case_insensitive",
    meta_tolerance_seconds: Annotated[
        int,
        Field(
            default=0,
            description="Dung sai thời gian (giây) cho created/modified (mặc định 0)",
        ),
    ] = 0,
    context_lines: Annotated[
        int,
        Field(
            default=3,
            description="Số dòng ngữ cảnh quanh vùng thay đổi (mặc định 3)",
        ),
    ] = 3,
    schema: Annotated[
        str,
        Field(
            default="dbo",
            description="Database schema mặc định khi tên object không có tiền tố (chỉ dùng cho sql/table, mặc định 'dbo')",
        ),
    ] = "dbo",
    xml_view: Annotated[
        str,
        Field(
            default="original",
            description="Chỉ dùng cho kind='xml': 'original' (hoặc 'raw')=so file gốc trên đĩa; 'flat' (hoặc 'expanded')=so sau khi expand ENTITY/Include (giống read_local_file option=2)",
        ),
    ] = "original",
    include_unified_diff: Annotated[
        bool,
        Field(
            default=False,
            description="Bật xuất chuỗi unified_diff (mặc định False để tiết kiệm token chat)",
        ),
    ] = False,
    include_text_snippets: Annotated[
        bool,
        Field(
            default=False,
            description="Bật trích xuất dòng code preview/snippet trong hunk (mặc định False, tool chỉ báo điểm khác biệt qua line ranges)",
        ),
    ] = False,
    max_hunks_summary: Annotated[
        int,
        Field(
            default=5,
            description="Số lượng hunk tối đa trả về trong mode='summary' (mặc định 5, kèm hunk_count thật và hunks_omitted)",
        ),
    ] = 5,
    max_hunks_detail: Annotated[
        int,
        Field(
            default=30,
            description="Số lượng hunk tối đa trả về trong mode='hunks' hoặc 'body' (mặc định 30)",
        ),
    ] = 30,
    inventory: Annotated[
        bool,
        Field(
            default=False,
            description="Chỉ dùng khi kind='folder': True=liệt kê file trong 1 thư mục (chỉ cần folder_a, không so sánh 2 bên, không omit tên file trùng). Mặc định False.",
        ),
    ] = False,
    list_identical: Annotated[
        bool,
        Field(
            default=False,
            description="Chỉ dùng khi kind='folder': True=liệt kê danh sách tên file trùng nhau trong summary.identical thay vì giấu trong omitted_identical_count. Mặc định False.",
        ),
    ] = False,
    ctx: Context = None,
) -> str:
    """
    MCP Tool compare_things: So sánh file bất kỳ trên đĩa (.xml, .ent, .txt, .sql, .js, .config...) trừ .f mã hóa và .xsd schema; folder tương tự; xml = convenience controller relative; sql/table = database objects.
    - kind='file': So sánh 2 file bất kỳ trên đĩa hoặc UNC trừ file .f mã hóa FBO và .xsd. Tự động phát hiện diff_reason (bom, line_ending, whitespace, binary, text_lines).
    - kind='folder': Quét và so sánh thư mục (loại trừ *.f mã hóa và *.xsd schema). Hỗ trợ 'seed' để lọc relative path / filename chứa từ khóa. 'detail'=False mặc định trả về summary gọn (chỉ danh sách tên file theo từng bucket missing_on_b/missing_on_a/different_content/different_meta), compared=[]. Đặt 'detail'=True để nhận compared[] chi tiết từng file kèm diff_reason. Khi byte khác nhưng normalized line bằng nhau, xếp vào different_meta với diff_reason (bom, line_ending, whitespace, encoding_or_bytes), không báo review_hunks giả.
    - kind='xml': Tiện ích so sánh controller XML relative dưới Controllers/ (không dùng cho .ent/.txt). Hỗ trợ 'seed' để tự discover relative path theo từ khóa (union hits 2 bên) khi chưa biết đường dẫn chính xác.
    - kind='sql', kind='table': So sánh procedure/function/view hoặc schema bảng giữa 2 database.
    Tư duy: Tool CHỈ BÁO ĐIỂM KHÁC BIỆT (khoảng dòng thay đổi, schema_diff, signals, metadata). CẤM preview/dump nội dung mặc định để tiết kiệm token chat.
    Semantics: project_source là nguồn clone/tham chiếu, project_target là project đang sửa.
    Tool là READ-ONLY, hoàn toàn không tự ý clone, ALTER, deploy hay copy/sửa file.
    """
    loop = asyncio.get_running_loop()

    async def _safe_report_progress(progress: float, total: float | None = None, message: str | None = None) -> None:
        if ctx is not None:
            try:
                await ctx.report_progress(progress=progress, total=total, message=message)
            except Exception:
                pass

    def on_progress(done: int, total: int, msg: str = "") -> None:
        if ctx is not None:
            try:
                asyncio.run_coroutine_threadsafe(
                    _safe_report_progress(
                        progress=float(done),
                        total=float(total) if total else None,
                        message=msg,
                    ),
                    loop,
                )
            except Exception:
                pass

    try:
        cfg = get_config()
        await _safe_report_progress(progress=0.0, total=100.0, message=f"Bắt đầu so sánh ({kind})...")
        result = await asyncio.to_thread(
            compare_things,
            kind=kind,
            project_source=project_source,
            project_target=project_target,
            object=object,
            seed=seed,
            seed_mode=seed_mode,
            db_type=db_type,
            mode=mode,
            file_a=file_a,
            file_b=file_b,
            folder_a=folder_a,
            folder_b=folder_b,
            detail=detail,
            detail_status=detail_status,
            include_compared=include_compared,
            ignore_line_endings=ignore_line_endings,
            ignore_whitespace=ignore_whitespace,
            max_diff_lines=max_diff_lines,
            max_objects=max_objects,
            recursive=recursive,
            compare_content=compare_content,
            hash_max_bytes=hash_max_bytes,
            include_glob=include_glob,
            exclude_glob=exclude_glob,
            name_compare=name_compare,
            meta_tolerance_seconds=meta_tolerance_seconds,
            context_lines=context_lines,
            schema=schema,
            xml_view=xml_view,
            include_unified_diff=include_unified_diff,
            include_text_snippets=include_text_snippets,
            max_hunks_summary=max_hunks_summary,
            max_hunks_detail=max_hunks_detail,
            inventory=inventory,
            list_identical=list_identical,
            config=cfg,
            on_progress=on_progress,
        )
        await _safe_report_progress(progress=100.0, total=100.0, message="So sánh hoàn tất.")

        return format_compare_result(result)
    except Exception as e:
        logger.error(f"compare_things execution error: {e}")
        return format_execution_error("compare_things", e)


# ============================================================================
# TOOL 7: search_files
# ============================================================================
@_maybe_tool(
    "search_files",
    annotations=ToolAnnotations(readOnlyHint=True),
)
async def search_files_tool(
    root: Annotated[
        str,
        Field(description="Path BẤT KỲ cần tìm kiếm: abs folder, abs FILE (search đúng file đó, files_candidate=1), project root, hoặc relative ('ClientScript', 'Grid') — MCP tự resolve qua sticky project context (hỗ trợ local hoặc UNC)"),
    ],
    pattern: Annotated[
        str,
        Field(default="", description="Từ khóa hoặc biểu thức chính quy (regex) cần tìm kiếm — bắt buộc khi mode='content'; bỏ trống được khi mode='definition'/'files_only' (files_only: có pattern thì lọc theo path/tên file, không đọc nội dung)"),
    ] = "",
    regex: Annotated[
        bool,
        Field(default=False, description="True=tìm theo regex; False=tìm literal text chính xác. Mặc định False."),
    ] = False,
    include_glob: Annotated[
        str,
        Field(
            default="*.{xml,aspx,js,html,config,ent,txt,sql}",
            description="Mẫu glob file cần quét (phân tách bởi dấu phẩy, hỗ trợ cú pháp mở rộng {...}).",
        ),
    ] = "*.{xml,aspx,js,html,config,ent,txt,sql}",
    glob: Annotated[
        str,
        Field(
            default="",
            description="Alias của include_glob (tương thích call cũ). Chỉ áp dụng khi include_glob để mặc định.",
        ),
    ] = "",
    exclude_glob: Annotated[
        str,
        Field(
            default="**/*.f,**/*.xsd,**/*.dll,**/*.pdb,**/bin/**",
            description="Mẫu glob file cần loại trừ (tự động loại trừ *.f mã hóa, *.xsd schema và file nhị phân).",
        ),
    ] = "**/*.f,**/*.xsd,**/*.dll,**/*.pdb,**/bin/**",
    recursive: Annotated[
        bool,
        Field(default=True, description="Quét đệ quy các thư mục con (mặc định True)"),
    ] = True,
    case_sensitive: Annotated[
        bool,
        Field(default=False, description="Phân biệt hoa thường (mặc định False)"),
    ] = False,
    max_files: Annotated[
        int,
        Field(default=0, description="Giới hạn số file đọc (mặc định 0 = quét HẾT mọi file ứng viên, chỉ dừng do time_budget_seconds hoặc max_total_matches). Chỉ đặt >0 khi muốn cố ý cắt sớm; khi đó đã có kết quả thì dừng ở số file này và trả truncated=true."),
    ] = 0,
    max_matches_per_file: Annotated[
        int,
        Field(default=5, description="Số lượng dòng khớp tối đa trên mỗi file (mặc định 5)"),
    ] = 5,
    max_total_matches: Annotated[
        int,
        Field(default=100, description="Tổng số dòng khớp tối đa trả về toàn bộ (mặc định 100)"),
    ] = 100,
    context_lines: Annotated[
        int,
        Field(default=0, description="Số dòng ngữ cảnh quanh dòng khớp (0=chỉ trả về dòng khớp, mặc định 0)"),
    ] = 0,
    prefer_name_match: Annotated[
        bool,
        Field(
            default=True,
            description="Ưu tiên quét các file có tên/path khớp pattern và các thư mục trọng yếu (Filter, Grid, Dir, ClientScript, Main, Templates) trước. Mặc định True.",
        ),
    ] = True,
    mode: Annotated[
        str,
        Field(
            default="content",
            description="'content' (mặc định, grep như cũ) | 'definition' (tìm nơi ĐỊNH NGHĨA symbol JS — trả definitions[], definition_found, usage_hint) | 'references' (list usage file:line của symbol — usages[] + definitions[] phân loại, dùng khi rename/refactor) | 'files_only' (chỉ list candidate path, không đọc nội dung — xác định phạm vi trước khi grep) | 'pages' (tra cứu link .aspx & tên menu/controller theo tên truyền vào pattern — tự phân biệt SP30+ đọc PageMetadata.xml/Metadata/Page*.xml, SP<30 đọc Main/*.aspx).",
        ),
    ] = "content",
    symbol: Annotated[
        str,
        Field(
            default="",
            description="Tên symbol khi mode='definition'/'references' (vd 'Base64', '$message', 'open$CreateVoucher'). Server tự build regex định nghĩa (function/var/window./assign/object literal) và escape ký tự đặc biệt.",
        ),
    ] = "",
    include_definitions: Annotated[
        bool,
        Field(
            default=True,
            description="Chỉ dùng khi mode='references': True=trả kèm definitions[] (mặc định); False=chỉ trả usages[].",
        ),
    ] = True,
    reference_file: Annotated[
        str,
        Field(
            default="",
            description="Optional override — đường dẫn ABSOLUTE tới 1 file trong project FBO khi root là relative và cần chỉ định đúng project (làm nhiều project xen kẽ). Thường bỏ trống nhờ sticky context.",
        ),
    ] = "",
    time_budget_seconds: Annotated[
        float,
        Field(
            default=0,
            description="Giới hạn thời gian wall-clock cho enumeration + scan (giây). 0 = dùng config search_files.time_budget_seconds (mặc định 45). Hết budget → trả partial với timed_out=true thay vì treo tới client timeout.",
        ),
    ] = 0,
    ctx: Context = None,
) -> str:
    """
    MCP Tool search_files: Tìm kiếm nội dung văn bản (grep) an toàn trong các thư mục dự án trên ổ đĩa local hoặc mạng UNC.
    - CẤM đọc file *.f mã hóa của FastBusiness và *.xsd (file schema/kiến trúc); tự động bỏ qua file nhị phân.
    - Hỗ trợ giải mã UTF-8 và Windows-1258 (CP1258).
    - Có chốt chặn số file và số kết quả để tránh làm tràn bộ nhớ/context.
    - status: 'found' | 'not_found' (đã quét HẾT candidate) | 'inconclusive' (0 kết quả nhưng chưa quét hết — KHÔNG kết luận không có; hẹp root/include_glob rồi gọi lại). Mặc định quét hết mọi file ứng viên để liệt kê đủ file chứa pattern; chỉ dừng sớm khi hết time_budget_seconds (45s) hoặc đủ max_total_matches. Luôn kiểm tra truncated=false và files_scanned == files_candidate trước khi kết luận.
    - root nhận path BẤT KỲ: abs folder, abs file (search đúng file đó), hoặc relative — MCP tự resolve qua sticky project context.
    - mode='definition' + symbol: trả lời "symbol X có được định nghĩa ở đâu / có tồn tại không" (definitions[] + definition_found + usage_hint) thay vì list hàng trăm dòng usage. definition_found=false + truncated → KHÔNG kết luận chưa định nghĩa, hẹp root/include_glob.
    - mode='files_only': list candidate path sau glob + priority sort, không mở file nào.
    - mode='pages' + pattern: tra cứu trang/menu theo tên (có dấu hoặc không dấu), mã trang hoặc controller — tự phân biệt SP30+ (App_Data/PageMetadata.xml + Metadata/Page*.xml) và SP<30 (Main/*.aspx), trả pages[] gồm aspx, link (Main/<id>.aspx), v, e, controller, source xếp theo độ khớp.
    - Lưu ý DX: Root rộng dễ truncated — ưu tiên Filter/, ClientScript/, hoặc glob tên controller; tool đã ưu tiên filename match.
    - Quét UNC root rộng: tool tự dừng sau time_budget_seconds và trả kết quả partial (timed_out=true) — hẹp root/include_glob rồi gọi lại.
    - MULTI-PROJECT: Làm 2 project xen kẽ → truyền abs path hoặc reference_file để pin project; sticky context theo call abs gần nhất (response kèm project_root/resolved_via + warnings khi context vừa đổi project).
    """
    loop = asyncio.get_running_loop()

    async def _safe_report_progress(progress: float, total: float | None = None, message: str | None = None) -> None:
        if ctx is not None:
            try:
                await ctx.report_progress(progress=progress, total=total, message=message)
            except Exception:
                pass

    def on_progress(done: int, total: int, msg: str = "") -> None:
        if ctx is not None:
            try:
                asyncio.run_coroutine_threadsafe(
                    _safe_report_progress(
                        progress=float(done),
                        total=float(total) if total else None,
                        message=msg,
                    ),
                    loop,
                )
            except Exception:
                pass

    try:
        cfg = get_config()
        budget = time_budget_seconds or float(
            (cfg.get("search_files") or {}).get("time_budget_seconds", 45.0)
        )
        # 'glob' là alias: chỉ dùng khi caller không truyền include_glob tường minh
        effective_include = include_glob
        if glob and include_glob == "*.{xml,aspx,js,html,config,ent,txt,sql}":
            effective_include = glob

        await _safe_report_progress(progress=0.0, total=100.0, message="Bat dau search_files...")
        result = await asyncio.to_thread(
            search_files,
            root=root,
            pattern=pattern,
            regex=regex,
            include_glob=effective_include,
            exclude_glob=exclude_glob,
            recursive=recursive,
            case_sensitive=case_sensitive,
            max_files=max_files,
            max_matches_per_file=max_matches_per_file,
            max_total_matches=max_total_matches,
            context_lines=context_lines,
            prefer_name_match=prefer_name_match,
            mode=mode,
            symbol=symbol,
            reference_file=reference_file,
            include_definitions=include_definitions,
            on_progress=on_progress,
            time_budget_seconds=budget,
        )
        await _safe_report_progress(progress=100.0, total=100.0, message="search_files hoan tat.")
        import json
        return json.dumps(result, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error(f"search_files execution error: {e}")
        return format_execution_error("search_files", e)


# ============================================================================
# TOOL 8: tool_help — route step -> tool/mode bằng Jev (entitlement-gated)
# ============================================================================
_JEV_CONFIG = load_jev_config()

if _JEV_CONFIG is not None:
    @_maybe_tool(
        "tool_help",
        annotations=ToolAnnotations(readOnlyHint=True),
    )
    def tool_help_tool(
        steps: Annotated[
            List[str],
            Field(
                description="Các bước plan agent định làm (mỗi step 1 câu: động từ hành động + đối tượng + đã biết path chưa). KHÔNG truyền raw UR — phải tự phân rã thành steps trước. VD: ['Tìm file chứa chuỗi dmku', 'Đọc summary Dir/X.xml', 'Check syntax file a.sql']."
            ),
        ],
        context: Annotated[
            Optional[Dict[str, Any]],
            Field(
                default=None,
                description=(
                    "Optional: {'task_requirement': '<UR nguyên văn>'} để Jev route chuẩn hơn. "
                    "Thêm khi cần: 'failed': {tool, args, error_code, message} — tool vừa lỗi "
                    "(truyền step lỗi làm steps[0]) → nhận recovery {decision fix_args|switch, next}; "
                    "'done': [task_type đã làm, vd 'paste_sql','db_object'] — linter không chèn lại; "
                    "'path'/'ext'/'db' — ngữ cảnh file/DB đang làm."
                ),
            ),
        ] = None,
    ) -> str:
        """Hỏi trước khi gọi tool thật: truyền các bước plan, nhận per-step
        {task_type, tool, call template, required_params, pitfalls,
        confidence, decision act|review|fallback, alternatives(>20%)}.
        task_type=no_match -> step đó không có tool phù hợp, agent tự xử lý.
        plan_patch/patched_plan = bước bắt buộc plan đang thiếu (clone proc
        trước khi sửa, check schema, read_option=4/3 quanh Edit XML,
        PARSEONLY trước F5, hỏi user trước deploy) — làm theo patched_plan.
        Dùng khi chưa chắc tool/mode/param — tránh gọi sai tốn token; tool
        lỗi mà khối recovery trong response chưa đủ → gọi lại kèm
        context.failed."""
        try:
            from tool_help.service import tool_help_with_meta
            from .utils import call_log as _call_log
            text, meta = tool_help_with_meta(
                *steps, context=context, jev_config=_JEV_CONFIG)
            # routing từng step → call log (không gửi agent) để ghép
            # step↔call sau này (scripts/jev_feedback)
            _call_log.set_pending_extra("tool_help", meta)
            return text
        except Exception as e:
            return format_execution_error("tool_help", e)


# ============================================================================
# TOOL 9: excel_handler — xuất mẫu in Excel (.xlsx) từ file Grid XML báo cáo
# ============================================================================
@_maybe_tool("excel_handler")
def excel_handler(
    grid_file: Annotated[
        str,
        Field(
            description="BẮT BUỘC. Path tuyệt đối file Grid XML của báo cáo (local hoặc UNC), vd 'z:\\FBI\\CHUBB\\SP2264\\App_Data\\Controllers\\Grid\\zcbccashflow.xml'. File phải là .xml nằm trong thư mục tên 'Grid'. Tool tự đọc XML: có thẻ <pivot> → Excel xoay (PivotTable thật qua PivotExcel.exe — cần Excel desktop), không có → Excel thường (template mau_chuan.xlsx: row9 '?h_<field>', row10 '!2.<field>{b:systotal=0}')."
        ),
    ],
    row_fields: Annotated[
        Optional[Union[str, List[str]]],
        Field(
            default=None,
            description="CHỈ khi grid có <pivot>. CSV 'a,b,c' hoặc list field cho vùng Row Labels. Token 'systotal' (cột tổng ẩn), '?h_<field>' (header field Report XML — caption động). Bỏ trống → auto = rowField + 'systotal' + field <view id='Grid'> dạng '?h_<name>' (trừ trùng dataFields). LƯU Ý: auto lấy TẤT CẢ field trong <view> — grid có cả cột VND lẫn '_nt' thì mẫu ra đủ cả hai. Muốn mẫu chuẩn chỉ VND / mẫu ngoại tệ chỉ '_nt' thì TRUYỀN TƯỜNG MINH ngay lần gọi này (vd chuẩn: 'xsearch,systotal,?h_stt,?h_ma_vv,?h_increase,...'; ngoại tệ: '...,?h_increase_nt,...'); KHÔNG xuất sai rồi vào Excel gỡ/kéo lại trường — pivot sẽ bể. 'xsearch' và 'systotal' luôn có trong danh sách và phải ẨN trên mẫu in.",
        ),
    ] = None,
    column_fields: Annotated[
        Optional[Union[str, List[str]]],
        Field(
            default=None,
            description="CHỈ khi grid có <pivot>. CSV/list field cho vùng Column Labels. Token 'npivot' = cột nhóm phụ báo cáo xoay FBO. Bỏ trống → auto = columnField + ',npivot'.",
        ),
    ] = None,
    value_fields: Annotated[
        Optional[Union[str, List[str]]],
        Field(
            default=None,
            description="CHỈ khi grid có <pivot>. CSV/list field cho vùng Values (mặc định Sum). Bỏ trống → auto = dataFields của <pivot> (nếu pivot khai 'gia_tri, gia_tri_nt' thì mẫu có cả hai). Mẫu chuẩn (VND) truyền 'gia_tri'; mẫu ngoại tệ truyền 'gia_tri_nt' — mẫu ngoại tệ không được có cột VND/gia_tri, mẫu chuẩn không được có cột '_nt'.",
        ),
    ] = None,
    output_path: Annotated[
        Optional[str],
        Field(
            default=None,
            description="Path .xlsx đích (kèm thư mục). Bỏ trống → thư mục mặc định '<Controllers>\\Templates\\Excel' + excel_name/<tên_grid>.xlsx. KHÔNG truyền cùng excel_name.",
        ),
    ] = None,
    excel_name: Annotated[
        Optional[str],
        Field(
            default=None,
            description="TÊN file .xlsx muốn xuất, vd 'zcbccashflow_01.xlsx' hoặc 'zcbccashflow_01' (thiếu đuôi tự thêm '.xlsx') — đặt trong '<Controllers>\\Templates\\Excel'. Bỏ trống → '<tên_grid>.xlsx'. KHÔNG truyền cùng output_path. Quy ước tên: '<ctrl>_01' = mẫu chuẩn (VND), '<ctrl>_02' = mẫu ngoại tệ (khớp form 110/120 trong Report XML). File đích đã tồn tại bị GHI ĐÈ không hỏi — nếu user đã format tay thì backup trước.",
        ),
    ] = None,
    defaults_only: Annotated[
        bool,
        Field(
            default=False,
            description="True → CHỈ trả JSON defaults (mode + row_csv/column_csv/value_csv cho pivot, hoặc headers cho normal) KHÔNG ghi file — xem gợi ý trước khi truyền override.",
        ),
    ] = False,
) -> str:
    """Xuất mẫu in Excel (.xlsx) từ file Grid XML của báo cáo FBO.
    GHI 2 THỨ: (1) file .xlsx đích — nếu đã tồn tại thì BỊ GHI ĐÈ, không hỏi;
    (2) Controllers/Report/<tên_grid>.xml — tự inject field h_* còn thiếu
    (chỉ khi file Report cùng tên tồn tại, không tạo file Report mới).
    Trả về dòng "Đã xuất mẫu Excel (<mode>): <path>" kèm dòng
    "Report XML: <status>" (updated / up_to_date / report_not_found /
    no_fields_block) và danh sách field đã thêm nếu có.

    Tự nhận diện thẻ <pivot>: có → Excel xoay (PivotTable, cần Excel desktop),
    không → Excel thường. Output mặc định
    Controllers/Templates/Excel/<tên_grid>.xlsx (vị trí templateFile của
    Report); đổi tên dùng excel_name, đổi đường dẫn dùng output_path.
    defaults_only=True chỉ trả JSON field gợi ý, KHÔNG ghi gì cả (kể cả
    Report XML) — nên gọi trước khi export thật.

    QUY TẮC MẪU XOAY (pivot):
    - Kéo ĐÚNG cột ngay từ lần gọi này (row_fields/value_fields tường minh);
      không sửa trường pivot trong Excel sau khi xuất (pivot bể).
    - Báo cáo có cả cột VND và '_nt': gọi 2 lần — mẫu chuẩn (_01) chỉ cột VND
      + value 'gia_tri'; mẫu ngoại tệ (_02) chỉ cột '_nt' + value 'gia_tri_nt'.
    - 'xsearch', 'systotal' luôn nằm trong row_fields nhưng phải ẨN trên mẫu
      in (cột A:B); Grid xoay không khai cột 'systotal' trong <view>, và
      <pivot indexView> = số field trong <view>.
    - Header Report XML của cột VND và '_nt' phải KHÁC chữ nhau (tên trường
      cache pivot trùng → Excel báo file hỏng).
    - Ô tiêu đề mẫu sinh ra dùng '!1.thang1/thang2/nam' — Filter phải trả
      các cột đó ở recordset 1, hoặc đổi sang dòng ngày
      '#?h_tu_ngay + + !1.tu_ngay + + ?h_den_ngay + + !1.den_ngay'.
    Chi tiết + format chuẩn: skill fbo-excel-pivot."""
    try:
        if defaults_only:
            from excel_handler import ExcelHandlerRequest
            from excel_handler.grid_parser import (
                build_pivot_defaults,
                has_pivot_tag,
                parse_header_fields,
            )
            req = ExcelHandlerRequest(grid_file=grid_file)
            from pathlib import Path
            xml = Path(req.grid_file).read_text(encoding="utf-8-sig")
            if has_pivot_tag(xml):
                payload = {"mode": "pivot", **build_pivot_defaults(xml)}
            else:
                payload = {
                    "mode": "normal",
                    "headers": [list(h) for h in parse_header_fields(xml)],
                }
            return json.dumps(payload, ensure_ascii=False, indent=2)

        from excel_handler import excel_handler
        result = excel_handler(
            grid_file=grid_file,
            row_fields=row_fields,
            column_fields=column_fields,
            value_fields=value_fields,
            output_path=output_path,
            excel_name=excel_name,
        )
        msg = f"Đã xuất mẫu Excel ({result.mode}): {result.output_path}"
        ru = result.report_update
        if ru is not None:
            msg += f"\nReport XML: {ru.status} ({ru.report_path})"
            if ru.added_fields:
                msg += "\nField h_* đã thêm: " + ", ".join(ru.added_fields)
        return msg
    except Exception as e:
        logger.error(f"excel_handler execution error: {e}")
        return format_execution_error("excel_handler", e)


# ============================================================================
# TOOL 10: acceptance_xml — format XML + auto UTF-8 BOM + check legacy FBO
# ============================================================================
@_maybe_tool("acceptance_xml")
def acceptance_xml_tool(
    file_paths: Annotated[
        Union[str, List[str]],
        Field(
            description="BẮT BUỘC. 1 path file .xml/.aspx hoặc nhiều path cách nhau bởi dấu phẩy (hoặc list). Path abs (local/UNC) hoặc relative (tự resolve qua sticky project). CHỈ chấp nhận .xml/.aspx — file khác loại được liệt vào invalid_files và các file còn lại vẫn xử lý bình thường."
        ),
    ],
    format: Annotated[
        Optional[bool],
        Field(
            default=None,
            description="True = format (pretty-print, GHI ĐÈ file) rồi mới check legacy; False = không format, chỉ check (nhưng vẫn tự thêm UTF-8 BOM nếu file thiếu). Bỏ trống → theo config.yaml format_in_acceptance (mặc định false).",
        ),
    ] = None,
    reference_file: Annotated[
        str,
        Field(
            default="",
            description="Optional. Path abs tới 1 file trong project FBO để resolve relative file_paths (khi làm nhiều project xen kẽ hoặc call đầu).",
        ),
    ] = "",
) -> str:
    """Kiểm tra (lint) file XML controller FBO sau khi agent sửa xong — gọi cuối
    phiên với danh sách Dir/Grid/Filter .xml vừa đụng tới. Không chấm điểm số:
    trả status ok/warning/error + diagnostics theo dòng. CÓ THỂ GHI FILE:
    luôn tự thêm BOM (kể cả format=false), và ghi đè khi format=true.
    File .aspx cũng chấp nhận nhưng CHỈ check/chuyển UTF-8 BOM (không format,
    không check legacy, bỏ qua param format).

    Pipeline per file .xml:
    1. Validate .xml/.aspx (file khác loại -> invalid, xử lý tiếp file còn lại).
    2. Auto thêm UTF-8 BOM nếu file là UTF-8 không BOM (luôn chạy, kể cả
       format=false — đây là thao tác ghi file duy nhất khi chỉ check).
       File .aspx thay bằng: chuyển sang UTF-8 BOM nếu chưa đúng.
    2b. Auto-fix (GHI FILE, Dir/Filter/Grid, chỉ phần nằm nguyên văn trong file,
       không sửa file entity): field Decimal/Int* thiếu items Numeric -> tự thêm
       <items style="Numeric"/>; <category index=N> không field nào trỏ tới ->
       xóa (không còn category nào -> xóa cả <categories>); field categoryIndex
       trỏ category không tồn tại -> xóa attr categoryIndex. Danh sách thay đổi
       ở result.auto_fixed[{action,field|category_index,line,message}] — agent
       KHÔNG cần tự sửa các lỗi này nữa.
    3. Format XML (ghi đè, giữ encoding/EOL) — theo param `format` hoặc
       config.yaml format_in_acceptance (mặc định false).
    4. File ngoài Controllers\\{Dir,Grid,Filter} (trừ Options/Message.xml)
    chỉ format/BOM, bỏ qua check legacy/DB (status skipped).
    5. Check legacy full: field trên view chưa khai báo, thừa/thiếu phần tử
    pattern, field chưa xuống view, numeric thiếu items style=Numeric, khóa
    chính vs code=, categoryIndex, anchor/split;
    Options/Message.xml check duplicate field.
    6. Check DB (app): mỗi <items information="col$object.col[%l]"> trên
    <field> được đối chiếu sys.columns — object (bảng/view) phải tồn tại và
    đủ cột; %l check thêm cột đuôi "2" (vd ten_kv%l -> ten_kv + ten_kv2).
    Thiếu -> warning nêu rõ cột nào cần sửa trong information. Không kết nối
    được DB thì bỏ qua (result kèm information_check_skipped).
    7. File *Approval.xml: controller name (tên file bỏ .xml) phải đăng ký
    trong Controllers\\Filter\\Config\\Initialize.xml và
    Controllers\\Grid\\Config\\Aggregation.v — thiếu -> warning.

    Trả JSON gọn: summary{total,ok,warning,error,...} (chỉ key khác 0) +
    root (thư mục chung, khi >1 file) + results[] per-file {file (tương đối
    so với root), status, auto_fixed["L<line> <msg>"], diagnostics["L<line>
    <E|W|I|H>: <msg>"]}; các cờ formatted/changed/bom_added/title_fixed chỉ
    xuất hiện khi true."""
    try:
        cfg = get_config()
        default_format = bool(cfg.get("format_in_acceptance", False))
        result = acceptance_xml(
            file_paths=file_paths,
            format=format,
            reference_file=reference_file,
            format_in_acceptance_default=default_format,
        )
        return format_acceptance_result(result)
    except Exception as e:
        logger.error(f"acceptance_xml execution error: {e}")
        return format_execution_error("acceptance_xml", e)


# ============================================================================
# Intercept ToolError để trả thông báo tiếng Việt chuẩn cho Agent
# ============================================================================
_orig_call_tool = server.call_tool


async def _safe_call_tool(name: str, arguments: dict, context=None):
    try:
        return await _orig_call_tool(name, arguments, context)
    except ToolError as e:
        msg = str(e)
        m = re.match(r"Error executing tool ([^:]+):\s*(.+)", msg, re.DOTALL)
        if m:
            tool_name = m.group(1).strip()
            body = m.group(2).strip()
            if "validation error" in body.lower() or "pydantic.dev" in body:
                vi_msg = format_validation_error_message(tool_name, body)
                raise ToolError(vi_msg) from None
        raise


server.call_tool = _safe_call_tool


# ============================================================================
# Call logging & Response oversize guard
# (docs/doc/gemini/GEMINI-mcp-call-logging.md & GEMINI-mcp-response-oversize-guard.md)
# ============================================================================
from .utils import call_log, response_compact, response_guard

call_log.init_call_logging()

_inner_call_tool = server.call_tool  # _safe_call_tool (ToolError → tiếng Việt)


async def _logged_call_tool(name: str, arguments: dict, context=None):
    t0 = time.perf_counter()
    try:
        result = await _inner_call_tool(name, arguments, context)
    except Exception as e:
        call_log.log_tool_call(
            name, arguments, (time.perf_counter() - t0) * 1000, exc=e
        )
        raise
    text, is_error = call_log.extract_response_text(result)
    # Nén JSON (bỏ indent + key nhiễu rỗng) trước recovery/guard
    result, text = response_compact.apply(name, result, text)
    # Lỗi có luật recovery → gắn "bước tiếp theo" (tool_help/recovery.py)
    try:
        from tool_help.recovery import attach_recovery, build_recovery

        rec = build_recovery(name, arguments or {}, text)
        if rec:
            result, text = attach_recovery(result, text, rec)
    except Exception:
        pass
    cfg = get_config()
    guard_cfg = cfg.get("response_guard") or {}
    max_chars = guard_cfg.get("max_chars", response_guard._MAX_RESPONSE_CHARS)
    result, guard_meta = response_guard.apply(name, result, text, max_chars=max_chars)
    call_log.log_tool_call(
        name, arguments, (time.perf_counter() - t0) * 1000,
        response_text=text, is_error=is_error, extra=guard_meta,
    )
    return result


server.call_tool = _logged_call_tool

