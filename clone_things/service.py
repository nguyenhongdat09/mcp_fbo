"""Main service implementation and facade dispatcher for clone_things tool."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

from query_database.connection import get_connection_config
from query_database.executor import execute_query, execute_sql_batches
from query_database.service import query_database
from query_database.bridges.summary_bridge import summary_object, resolve_object_ref
from find_entity_by_xml.bridges.summary_xml_bridge import summary_xml

from .file_manager import (
    resolve_output_file,
    append_script_block,
    append_not_found_summary,
    ensure_use_db_sections,
    object_already_in_sql_file,
)
from .open_editor import open_file_for_user

from .helpers import (
    DEFAULT_EXTRA_EXCLUDES,
    SYSTEM_NOISE_NAMES,
    is_system_noise_name,
    normalize_fbo_db_table,
    to_partition_structure_name,
    normalize_object_name,
    is_excluded,
    parse_object_list,
    MODE_GET_TOKEN_MAP,
    parse_mode_get,
    parse_mode_recursion,
    parse_mode_read,
)
from .script_transform import (
    wrap_check_exists,
    transform_create_to_alter,
)
from .db_ops import (
    DB_LOOKUP_ORDER,
    load_project_db_connections,
    find_object_on_side,
    classify_dependency,
    check_object_exists_and_type,
    is_object_encrypted,
    fetch_object_script,
    extract_object_dependencies,
    deploy_script_to_target,
)
from .type0_flow import execute_type0_flow
from .type1_flow import execute_type1_flow
from .type2_data_clone import execute_type2_data_clone
from .type3_file_clone import run_type3_file_clone, coerce_bool
from .type4_template import run_type4_template
from .type5_new_sql_file import run_type5_new_sql_file
from .type6_save_as import run_type6_save_as
from .page_registry import register_page_line

logger = logging.getLogger("clone_things")


def _run_page_register(
    page: Any,
    project_source: str,
    project_target: str,
    execute: Any,
    type: int,
    warnings: list[str],
    start_time: float,
) -> dict[str, Any]:
    """Page-only mode: chỉ nhét dòng <page> vào <!--Customize--> của
    PageMetadata.xml (không clone gì thêm)."""
    if not project_source or not str(project_source).strip():
        return {
            "success": False,
            "spec_version": "1.0",
            "type": type,
            "error_code": "invalid_project_source",
            "message": "project_source is required",
            "warnings": warnings,
        }
    root = str(project_target or "").strip() or str(project_source).strip()
    res = register_page_line(Path(root), page, coerce_bool(execute))
    ok = res.get("status") in ("added", "planned")
    res.update(
        {
            "success": True,
            "spec_version": "1.0",
            "type": type,
            "mode": "page_register",
            "project_source": project_source,
            "project_target": project_target,
            "execute": coerce_bool(execute),
            "agent_message": (
                "Đã thêm dòng <page> vào <!--Customize--> của "
                "App_Data/PageMetadata.xml." if ok
                else "Page chưa được thêm — xem entries[].status."
            ),
            "warnings": warnings,
            "elapsed_ms": int((time.perf_counter() - start_time) * 1000),
        }
    )
    return res


def _merge_page_param(
    result: dict[str, Any],
    page: Any,
    project_source: str,
    project_target: str,
    execute: Any,
    warnings: list[str],
) -> dict[str, Any]:
    """Post-step: nhét dòng <page> (param page) sau flow type chính."""
    if not isinstance(result, dict):
        return result
    if result.get("success") is False or result.get("needs_user_confirm"):
        warnings.append(
            "page_skipped: flow chính chưa xong — gọi lại với page sau"
        )
        return result
    root = str(project_target or "").strip() or str(project_source or "").strip()
    res = register_page_line(Path(root), page, coerce_bool(execute))
    result["page_param"] = res
    if res.get("status") not in ("added", "planned"):
        detail = "; ".join(
            f'{e.get("id", "?")}={e["status"]}' for e in res.get("entries", [])
        ) or res.get("status", "")
        warnings.append(f"page_not_registered: {detail}")
    return result


def clone_things(
    object: str = "",
    project_source: str = "",
    project_target: str = "",
    type: int = 0,
    path_to_pasted: str = "",
    schema: str = "dbo",
    db_type: str = "app",
    max_objects: int = 50,
    open_file: bool | None = None,
    exclude_like: list[str] | None = None,
    mode_get: str = "proc",
    mode_recursion: str | int = "0",
    mode_read: str | int = 1,
    execute: bool | str = False,
    execute_clone: bool | str | None = None,
    overwrite: bool | str = False,
    confirm_overwrite: bool | str = False,
    expand_dirs: bool | str = False,
    max_files: int = 100,
    copy_filter: str = "",
    list_presets: bool | str = False,
    planned_sample_size: int = 10,
    table: str = "",
    where: str = "",
    new_name: str = "",
    page: Any = "",
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    BƯỚC 1 BẮT BUỘC khi cần clone object SQL (table/proc/func/view) giữa 2 dự án FBO hoặc lấy ra sửa:
    - type=0: Clone thiếu từ source sang target, target-first, đệ quy dependency.
    - type=1: Paste-for-edit trên project_source ra file .sql dạng ALTER (proc/func/view) hoặc CREATE (table).
    - type=2: Clone DATA — DELETE FROM <table> WHERE <where> + INSERT INTO từng dòng ra file .sql.
    - type=3: Copy file bất kỳ (relative, list, glob, preset) từ project_source sang project_target.
    - type=4: Paste template suite đóng gói sẵn (template/<name>/) vào project_target — đổi tên file + rewrite token nội dung theo manifest. object='?' để list template.
    - type=5: Tạo file .sql temp rỗng (UTF-8 BOM) trong sql_temp_folder để viết script tay — object không bắt buộc, project_source bắt buộc.
    - type=6: Save-as — clone chức năng có sẵn theo title hoặc tên controller. object="saveas:<ctrl|title>-><new_ctrl>"; clone suite file (delegate type=3) + export proc ra .sql temp.

    Args:
        object: Tên object SQL hoặc path .xml controller (hoặc file/glob/preset cho type=3)
        project_source: Absolute path tới project FBO nguồn
        project_target: Absolute path tới project FBO đích (bắt buộc với type=0; type=3 được để trống khi clone trong cùng project_source; bỏ qua khi type=1)
        type: 0 = SQL clone giữa 2 project (mặc định), 1 = paste-for-edit, 3 = file clone, 4 = paste template bundled vào project_target, 5 = tạo file .sql temp rỗng, 6 = save-as chức năng có sẵn
        path_to_pasted: File .sql để append; để trống = tự tạo temp và mở editor
        schema: Schema mặc định (default: "dbo")
        db_type: Ưu tiên lookup — "app" (app→sys) hoặc "sys" (sys→app). Mặc định luôn quét cả hai DB.
        max_objects: Giới hạn số object xử lý (default: 50)
        open_file: Mở file trên editor sau khi ghi. None (default) = theo config clone_things.open_file (mặc định false); tool MCP truyền explicit. File mở vào cửa sổ đang có (reuse-window), không tạo cửa sổ mới.
        exclude_like: Regex bổ sung loại trừ khỏi dependency con
        mode_get: Lọc loại object khi seed từ XML trong type=1 (default: "proc")
        mode_recursion: Đệ quy dependency trong type=1 ("0" hoặc "1", default: "0")
        mode_read: Chế độ đọc trong type=1 (0: ghi file .sql, 1: metadata summary, 3: full SQL body)
        execute: Thực hiện copy file thật trong type=3 (default: False = dry-run)
        execute_clone: Alias của execute (nếu khác None thì dùng)
        overwrite: Cho phép ghi đè file đã tồn tại trên target trong type=3 (default: False)
        table: Tên bảng cần clone data (type=2). Khi truyền table+where → chạy data clone bất kể type
        where: Điều kiện lọc dòng cho data clone (bắt buộc khi table được truyền)
        new_name: Tên controller mới cho type=4 (vd 'zccnsldkbctdo') — dùng thay token {new} trong tên file và nội dung
        page: Dòng <page id=".." v=".." e=".." controller=".." template=".."/> (hoặc list dòng) — nhét vào block <!--Customize--> của App_Data/PageMetadata.xml trên project đích (SP30+). object trống → chỉ đăng ký page. Thiếu template → tool tự gợi ý theo khuôn fragment + họ controller
        config: Cấu hình hệ thống từ config.yaml
    """
    start_time = time.perf_counter()
    warnings: list[str] = []

    logger.info("clone_things invoked with type=%s, object=%s, project_source=%s", type, object, project_source)

    if config is None:
        try:
            from fastbusiness_mcp.mcp_app import get_config
            config = get_config()
        except Exception:
            config = {}

    # Override max_objects / open_file / execute_clone from config if not passed
    clone_cfg = config.get("clone_things") or {}
    if max_objects == 50 and "max_objects" in clone_cfg:
        max_objects = int(clone_cfg["max_objects"])
    if open_file is None:
        open_file = bool(clone_cfg.get("open_file", False))
    cfg_execute_clone = bool(clone_cfg.get("execute_clone", clone_cfg.get("Execute_clone", False)))
    execute_clone_effective = execute_clone if execute_clone is not None else cfg_execute_clone
    open_editor_cmd = clone_cfg.get("open_editor_cmd", "auto")

    # Page-only mode: param page + object trống → chỉ đăng ký dòng <page>
    # vào <!--Customize--> của PageMetadata.xml (SP30+), không clone.
    page_only = (
        bool(page)
        and not str(object or "").strip()
        and not str(table or "").strip()
    )
    if page_only:
        return _run_page_register(
            page,
            project_source,
            project_target,
            execute_clone if execute_clone is not None else execute,
            type,
            warnings,
            start_time,
        )

    # Early check for list_presets in type=3
    if type == 3 and (coerce_bool(list_presets) or (isinstance(object, str) and object.strip().lower() == "preset:?")):
        return run_type3_file_clone(
            object=object,
            list_presets=True,
            start_time=start_time,
        )

    # type=4: paste template — object='?'/'list' để xem template có sẵn
    if type == 4:
        result = run_type4_template(
            object=object,
            new_name=new_name,
            project_target=project_target,
            execute=execute if execute_clone is None else execute_clone,
            overwrite=overwrite,
            confirm_overwrite=confirm_overwrite,
            warnings=warnings,
            start_time=start_time,
        )
        if page:
            result = _merge_page_param(
                result,
                page,
                project_source,
                project_target,
                execute_clone if execute_clone is not None else execute,
                warnings,
            )
        return result

    # 1. Validation
    if type not in (0, 1, 2, 3, 5, 6):
        logger.warning("Unsupported type requested: %s", type)
        return {
            "success": False,
            "spec_version": "1.0",
            "type": type,
            "error_code": "unsupported_type",
            "message": f"type={type} not implemented; only type=0 (SQL clone), type=1 (paste-for-edit), type=2 (data clone), type=3 (file clone), type=4 (template paste), type=5 (new sql file), and type=6 (save-as) are supported",
            "path_to_pasted": None,
            "cloned": [],
            "skipped_exists": [],
            "skipped_noise": [],
            "not_found_both": [],
            "warnings": [],
        }

    # Data clone mode: type=2 hoặc agent truyền table (ưu tiên hơn type/object)
    data_mode = (type == 2) or bool(str(table or "").strip())
    if data_mode:
        if not str(table or "").strip():
            logger.warning("type=2 requested without table parameter")
            return {
                "success": False,
                "spec_version": "1.0",
                "type": 2,
                "mode": "data_clone",
                "error_code": "missing_table",
                "message": "table is required when type=2 (data clone)",
                "path_to_pasted": None,
                "warnings": warnings,
            }
        if not str(where or "").strip():
            logger.warning("Data clone requested without where parameter")
            return {
                "success": False,
                "spec_version": "1.0",
                "type": 2,
                "mode": "data_clone",
                "error_code": "missing_where",
                "message": "where is required for data clone (điều kiện lọc dòng, vd: ma_ct = 'DDV')",
                "path_to_pasted": None,
                "warnings": warnings,
            }

    if not data_mode and type != 5 and (not object or not str(object).strip()):
        logger.warning("Empty object parameter provided")
        err_res: dict[str, Any] = {
            "success": False,
            "spec_version": "1.0",
            "type": type,
            "error_code": "invalid_object",
            "message": "object is required",
            "path_to_pasted": None,
            "warnings": [],
        }
        if type == 1:
            err_res["pasted"] = []
            err_res["skipped_already_in_file"] = []
            err_res["not_found_source"] = []
        else:
            err_res["cloned"] = []
            err_res["skipped_exists"] = []
            err_res["skipped_noise"] = []
            err_res["not_found_both"] = []
        return err_res

    if type == 1 and not data_mode:
        parsed_mode_read, mode_read_err = parse_mode_read(mode_read)
        if mode_read_err:
            logger.warning("Invalid mode_read: %s", mode_read_err)
            return {
                "success": False,
                "spec_version": "1.0",
                "type": 1,
                "error_code": "invalid_mode_read",
                "message": mode_read_err,
                "mode_read": mode_read,
                "path_to_pasted": None,
                "pasted": [],
                "analyzed": [],
                "skipped_already_in_file": [],
                "not_found_source": [],
                "warnings": warnings,
            }

        parsed_kinds, mode_get_warns = parse_mode_get(mode_get)
        warnings.extend(mode_get_warns)
        if not parsed_kinds:
            logger.warning("Invalid mode_get: %s", mode_get)
            return {
                "success": False,
                "spec_version": "1.0",
                "type": 1,
                "error_code": "invalid_mode_get",
                "message": f"Invalid mode_get '{mode_get}': no recognized object kinds",
                "mode_read": parsed_mode_read,
                "path_to_pasted": None,
                "pasted": [],
                "analyzed": [],
                "skipped_already_in_file": [],
                "not_found_source": [],
                "warnings": warnings,
            }

        parsed_rec, rec_err = parse_mode_recursion(mode_recursion)
        if rec_err:
            logger.warning("Invalid mode_recursion: %s", rec_err)
            return {
                "success": False,
                "spec_version": "1.0",
                "type": 1,
                "error_code": "invalid_mode_recursion",
                "message": rec_err,
                "mode_read": parsed_mode_read,
                "path_to_pasted": None,
                "pasted": [],
                "analyzed": [],
                "skipped_already_in_file": [],
                "not_found_source": [],
                "warnings": warnings,
            }

        if parsed_mode_read == 3 and parsed_rec == 1:
            logger.warning("mode_read=3 combined with mode_recursion=1 is not allowed")
            return {
                "success": False,
                "spec_version": "1.0",
                "type": 1,
                "error_code": "invalid_mode_read_combo",
                "message": "mode_read=3 requires mode_recursion=0; recursion with full body is not allowed",
                "mode_read": 3,
                "path_to_pasted": None,
                "pasted": [],
                "analyzed": [],
                "skipped_already_in_file": [],
                "not_found_source": [],
                "warnings": warnings,
            }

    if not project_source or not str(project_source).strip():
        logger.warning("Missing project_source parameter")
        err_res = {
            "success": False,
            "spec_version": "1.0",
            "type": type,
            "error_code": "invalid_project_source",
            "message": "project_source is required",
            "path_to_pasted": None,
            "warnings": [],
        }
        if type == 1:
            err_res["pasted"] = []
            err_res["skipped_already_in_file"] = []
            err_res["not_found_source"] = []
        else:
            err_res["cloned"] = []
            err_res["skipped_exists"] = []
            err_res["skipped_noise"] = []
            err_res["not_found_both"] = []
        return err_res

    if not Path(project_source).is_absolute():
        logger.warning("project_source is not an absolute path: %s", project_source)
        err_res = {
            "success": False,
            "spec_version": "1.0",
            "type": type,
            "error_code": "invalid_project_source",
            "message": f"project_source must be an absolute path: {project_source}",
            "path_to_pasted": None,
            "warnings": [],
        }
        if type == 1:
            err_res["pasted"] = []
            err_res["skipped_already_in_file"] = []
            err_res["not_found_source"] = []
        else:
            err_res["cloned"] = []
            err_res["skipped_exists"] = []
            err_res["skipped_noise"] = []
            err_res["not_found_both"] = []
        return err_res

    if type == 0 and not data_mode:
        if not project_target or not str(project_target).strip():
            logger.warning("Missing project_target parameter for type=0")
            err_res = {
                "success": False,
                "spec_version": "1.0",
                "type": 0,
                "error_code": "invalid_project_target",
                "message": "project_target is required when type=0",
                "path_to_pasted": None,
                "warnings": [],
                "cloned": [],
                "skipped_exists": [],
                "skipped_noise": [],
                "not_found_both": [],
            }
            return err_res

        if not Path(project_target).is_absolute():
            logger.warning("project_target is not an absolute path: %s", project_target)
            err_res = {
                "success": False,
                "spec_version": "1.0",
                "type": 0,
                "error_code": "invalid_project_target",
                "message": f"project_target must be an absolute path: {project_target}",
                "path_to_pasted": None,
                "warnings": [],
                "cloned": [],
                "skipped_exists": [],
                "skipped_noise": [],
                "not_found_both": [],
            }
            return err_res
    elif type in (3, 6) and not data_mode:
        if project_target and str(project_target).strip():
            if not Path(project_target).is_absolute():
                logger.warning("project_target is not an absolute path: %s", project_target)
                return {
                    "success": False,
                    "spec_version": "1.0",
                    "type": type,
                    "error_code": "invalid_project_target",
                    "message": f"project_target must be an absolute path: {project_target}",
                    "path_to_pasted": None,
                    "warnings": [],
                }

    # Sticky context — chỉ nuôi theo project_target (project đang thao tác).
    # project_source chỉ detect để echo, KHÔNG được đổi sticky context của
    # các call sau (clone từ project khác không được lái session).
    from xml_fbograph.utils.any_path import project_switch_message, resolve_any_path

    ctx_root: str | None = None
    ctx_switched_from: str | None = None
    if project_source and str(project_source).strip():
        _src_res = resolve_any_path(str(project_source), feed_sticky=False)
        if _src_res.ok and _src_res.project_root:
            ctx_root = _src_res.project_root
    if project_target and str(project_target).strip():
        _tgt_res = resolve_any_path(str(project_target))
        if _tgt_res.ok and _tgt_res.project_root:
            ctx_switched_from = _tgt_res.switched_from
            ctx_root = _tgt_res.project_root
    _switch_msg = project_switch_message(ctx_switched_from, ctx_root)
    if _switch_msg:
        warnings.append(_switch_msg)

    # Dispatch based on type
    if data_mode:
        result = execute_type2_data_clone(
            table=table,
            where=where,
            project_source=project_source,
            path_to_pasted=path_to_pasted,
            schema=schema,
            db_type=db_type,
            open_file=open_file,
            open_editor_cmd=open_editor_cmd,
            clone_cfg=clone_cfg,
            config=config,
            warnings=warnings,
            start_time=start_time,
        )
    elif type == 3:
        resolved_exec = execute_clone if execute_clone is not None else execute
        result = run_type3_file_clone(
            object=object,
            project_source=project_source,
            project_target=project_target,
            execute=resolved_exec,
            overwrite=overwrite,
            confirm_overwrite=confirm_overwrite,
            expand_dirs=expand_dirs,
            max_files=max_files,
            copy_filter=copy_filter,
            list_presets=list_presets,
            planned_sample_size=planned_sample_size,
            warnings=warnings,
            start_time=start_time,
        )
    elif type == 6:
        result = run_type6_save_as(
            object=object,
            project_source=project_source,
            project_target=project_target,
            execute=execute_clone if execute_clone is not None else execute,
            overwrite=overwrite,
            confirm_overwrite=confirm_overwrite,
            expand_dirs=expand_dirs,
            max_files=max_files,
            schema=schema,
            open_file=open_file,
            open_editor_cmd=open_editor_cmd,
            config=config,
            warnings=warnings,
            start_time=start_time,
        )
    elif type == 5:
        result = run_type5_new_sql_file(
            object=object,
            project_source=project_source,
            path_to_pasted=path_to_pasted,
            open_file=open_file,
            open_editor_cmd=open_editor_cmd,
            config=config,
            warnings=warnings,
            start_time=start_time,
        )
    elif type == 1:
        result = execute_type1_flow(
            object=object,
            project_source=project_source,
            project_target=project_target,
            path_to_pasted=path_to_pasted,
            schema=schema,
            db_type=db_type,
            max_objects=max_objects,
            open_file=open_file,
            open_editor_cmd=open_editor_cmd,
            clone_cfg=clone_cfg,
            config=config,
            parsed_mode_read=parsed_mode_read,
            parsed_kinds=parsed_kinds,
            parsed_rec=parsed_rec,
            mode_get=mode_get,
            warnings=warnings,
            start_time=start_time,
        )
    else:
        result = execute_type0_flow(
            object=object,
            project_source=project_source,
            project_target=project_target,
            path_to_pasted=path_to_pasted,
            schema=schema,
            db_type=db_type,
            max_objects=max_objects,
            open_file=open_file,
            open_editor_cmd=open_editor_cmd,
            execute_clone=execute_clone_effective,
            exclude_like=exclude_like,
            config=config,
            warnings=warnings,
            start_time=start_time,
        )

    if isinstance(result, dict):
        result.setdefault("project_root", ctx_root)
        if ctx_root:
            result.setdefault("resolved_via", "absolute")
    if page:
        result = _merge_page_param(
            result,
            page,
            project_source,
            project_target,
            execute_clone if execute_clone is not None else execute,
            warnings,
        )
    return result
