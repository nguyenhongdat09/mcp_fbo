"""API chính: file_path + entity names → nội dung hoặc path entity (lxml, không cần .exe)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .entity_cache import normalize_entity_name
from .facade import resolve_entities


_config: dict | None = None


def set_config(config: dict | None) -> None:
    global _config
    _config = config


def normalize_modes(mode: str | list[str] | None) -> set[str]:
    """Chuẩn hóa mode MCP → {'content'}, {'path'}, {'list'} và/hoặc {'checking'}."""
    if mode is None:
        return {"content"}

    items = [mode] if isinstance(mode, str) else list(mode)
    result: set[str] = set()
    for item in items:
        value = (item or "").strip().lower()
        if value in ("content", "0"):
            result.add("content")
        elif value in ("path", "1"):
            result.add("path")
        elif value in ("list", "2", "list_all", "get_all_entity"):
            result.add("list")
        elif value in ("checking", "3", "check"):
            result.add("checking")
    return result or {"content"}


def _entity_to_content_dict(record: dict) -> dict[str, Any]:
    content = record.get("value")
    # value None = entity SYSTEM chưa đọc nội dung; "" = entity inline khai báo rỗng.
    if content is None and record.get("sourceFile"):
        from .entity_resolver import read_file_content
        content = read_file_content(record.get("sourceFile"))
    content = content or ""
    return {
        "name": record.get("name"),
        "found": True,
        "content": content,
    }


def _entity_to_path_dict(record: dict) -> dict[str, Any]:
    declared_in_file = record.get("declaredInFile") or record.get("sourceFile") or ""
    source_line = record.get("line") or -1
    # Entity SYSTEM: "line" là dòng trong file nguồn, "declaredLine" là dòng khai báo.
    declared_line = record.get("declaredLine") or source_line
    source_file = record.get("sourceFile") or ""
    
    watch_set = set()
    if declared_in_file:
        watch_set.add(declared_in_file)
    if source_file:
        watch_set.add(source_file)
        
    return {
        "name": record.get("name"),
        "found": bool(declared_in_file),
        "source_file": source_file,
        "line": source_line,
        "declared_in_file": declared_in_file,
        "declared_line": declared_line,
        "system_file": record.get("systemUrl") or "",
        "watch_files": list(watch_set),
    }


def get_xml_entities(
    file_path: str,
    entities: list[str] | None = None,
    *,
    mode: str | list[str] | None = "content",
    force_reload: bool = False,
    list_all: bool = False,
    get_all_entity: bool = False,
    config: dict | None = None,
    source_roots: list[str] | None = None,
) -> dict[str, Any]:
    """
    Đọc XML entity trực tiếp bằng lxml (parse DTD + external .ent).

    Args:
        file_path: Đường dẫn file XML (.xml, .f, ...) — abs hoặc relative
            (relative resolve qua sticky project context)
        entities: Danh sách tên entity (có hoặc không có &...;)
        mode: "content" (mode 0), "path" (mode 1), "list" (mode 2),
            "checking" (mode 3 — check entity undeclared/SYSTEM file thiếu)
        force_reload: Bỏ cache parse trong memory và parse lại
        list_all: Tương đương mode="list"
        get_all_entity: Tương đương mode="list"
        config: Giữ để tương thích MCP (không còn dùng ReadXML.exe)
        source_roots: Project root NGUỒN (abs path list) cho mode checking —
            file/entity thiếu ở đây nhưng có sẵn ở source.
    """
    # Sticky context visibility — resolve path qua resolver chung để nuôi
    # context + echo project_root; resolve fail thì giữ nguyên path cũ.
    from xml_fbograph.utils.any_path import project_switch_message, resolve_any_path

    resolved = None
    path_arg = str(file_path or "").strip()
    if path_arg:
        _r = resolve_any_path(path_arg)
        if _r.ok:
            resolved = _r
            path_arg = _r.abs_path

    result = _get_xml_entities_impl(
        path_arg or file_path,
        entities,
        mode=mode,
        force_reload=force_reload,
        list_all=list_all,
        get_all_entity=get_all_entity,
        config=config,
        source_roots=source_roots,
    )
    if resolved is not None and isinstance(result, dict):
        result.setdefault("project_root", resolved.project_root)
        result.setdefault("resolved_via", resolved.resolved_via)
        warn = project_switch_message(resolved.switched_from, resolved.project_root)
        if warn:
            warns = result.setdefault("warnings", [])
            if isinstance(warns, list):
                warns.append(warn)
    return result


def _get_xml_entities_impl(
    file_path: str,
    entities: list[str] | None = None,
    *,
    mode: str | list[str] | None = "content",
    force_reload: bool = False,
    list_all: bool = False,
    get_all_entity: bool = False,
    config: dict | None = None,
    source_roots: list[str] | None = None,
) -> dict[str, Any]:
    _ = config if config is not None else _config
    modes = normalize_modes(mode)
    want_content = "content" in modes
    want_path = "path" in modes
    want_list = "list" in modes or list_all or get_all_entity
    want_checking = "checking" in modes

    file_path = str(file_path or "").strip()
    if not file_path:
        return {"success": False, "error": "file_path is required"}

    xml_path = Path(file_path)
    if not xml_path.is_file():
        if want_checking:
            # checking tự xử lý file thiếu / .f fallback trong file_resolver
            from check_things.service import check_entities

            return {
                "success": True,
                "file_path": file_path,
                "mode": sorted(modes),
                "reloaded": force_reload,
                "entity_count": 0,
                "checking": check_entities([file_path], source_roots=source_roots),
            }
        return {"success": False, "error": f"File không tồn tại: {file_path}", "file_path": file_path}

    if want_path and not entities and not want_list:
        return {
            "success": False,
            "error": "mode=path cần truyền entities (array tên entity)",
            "file_path": file_path,
        }

    auto_list = False
    if not want_list and not entities and want_content and not want_path:
        # content thiếu entities: tự chuyển sang list thay vì báo lỗi.
        want_list = True
        auto_list = True

    requested = entities or []
    normalized_names = [normalize_entity_name(raw_name) for raw_name in requested]
    normalized_names = [name for name in normalized_names if name]

    try:
        res = resolve_entities(str(xml_path), force_reload=force_reload)
        all_entities = {}
        for name, ent in res["system_entities"].items():
            ent_copy = ent.copy()
            ent_copy["name"] = name
            all_entities[name] = ent_copy
    except Exception as exc:
        return {
            "success": False,
            "error": f"Lỗi parse XML entity: {exc}",
            "file_path": file_path,
            "mode": sorted(modes),
        }

    base_result: dict[str, Any] = {
        "success": True,
        "file_path": file_path,
        "mode": sorted(modes),
        "reloaded": force_reload,
        "entity_count": len(all_entities),
    }
    if auto_list:
        base_result["warnings"] = [
            "Không truyền entities nên tự chuyển sang mode='list'. "
            "Muốn lấy nội dung thì gọi mode='content' kèm entities=[...] "
            "theo tên trong danh sách này."
        ]

    if want_checking:
        # checking: entity &name; chưa khai báo + SYSTEM entity trỏ file thiếu.
        # Combine được với mode khác (checking+list); standalone thì return sớm.
        from check_things.service import check_entities

        base_result["checking"] = check_entities(
            [str(xml_path)], source_roots=source_roots
        )
        if not (want_content or want_path or want_list):
            return base_result

    if want_list:
        entity_list = []
        for name, ent in res.get("system_entities", {}).items():
            declared_in = str(Path(ent.get("declaredInFile") or ent.get("sourceFile") or "")).lower()
            if declared_in != str(xml_path).lower():
                continue
            
            val = ent.get("value")
            val_preview = (val[:117] + "...") if val and len(val) > 120 else val
            entity_list.append({
                "name": name,
                "kind": "general",
                "is_external": bool(ent.get("systemUrl")),
                "system_path": ent.get("systemUrl") or None,
                "value_preview": None if ent.get("systemUrl") else val_preview,
                "line": ent.get("declaredLine") or ent.get("line") or -1,
            })
            
        base_result["entity_count"] = len(entity_list)
        base_result["entities"] = entity_list
        if not want_content and not want_path:
            return base_result

    if want_content:
        if normalized_names:
            content_results: list[dict[str, Any]] = []
            for norm in normalized_names:
                hit = all_entities.get(norm)
                if hit:
                    content_results.append(_entity_to_content_dict(hit))
                else:
                    content_results.append(
                        {
                            "name": norm,
                            "found": False,
                            "content": "",
                            "hint": "Entity không có trong DTD của file XML.",
                        }
                    )
            base_result["entities"] = content_results

    if want_path:
        path_results: list[dict[str, Any]] = []
        for norm in normalized_names:
            hit = all_entities.get(norm)
            if hit:
                path_results.append(_entity_to_path_dict(hit))
            else:
                path_results.append(
                    {
                        "name": norm,
                        "found": False,
                        "source_file": "",
                        "line": -1,
                        "hint": "Entity không có trong DTD của file XML.",
                    }
                )
        base_result["entity_paths"] = path_results

    return base_result
