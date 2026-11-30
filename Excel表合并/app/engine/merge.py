from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .mapping import unique_headers
from .models import FieldBinding, MergeOptions, SheetRef, SheetScan
from .scan import _read_csv_rows, _read_xlsx_rows, cell_to_text


@dataclass
class MergeWarning:
    source: str
    message: str


@dataclass
class MergeResult:
    frame: pd.DataFrame
    rows: int
    columns: list[str]
    source_count: int
    warnings: list[MergeWarning] = field(default_factory=list)
    skipped: list[MergeWarning] = field(default_factory=list)


def _load_frame(scan: SheetScan) -> pd.DataFrame:
    path = Path(scan.ref.path)
    suffix = path.suffix.lower()
    if suffix == ".csv":
        rows = _read_csv_rows(path)
    else:
        _name, rows, _ = _read_xlsx_rows(path, scan.ref.sheet_name)
    header_row = scan.ref.header_row
    if header_row > len(rows):
        raise ValueError(f"{scan.label} 表头行超出范围")
    raw = [cell_to_text(item) for item in rows[header_row - 1]]
    while raw and raw[-1] == "":
        raw.pop()
    headers = unique_headers(raw)
    records: list[dict[str, str]] = []
    for row in rows[header_row:]:
        values = [cell_to_text(item) for item in row[: len(headers)]]
        if len(values) < len(headers):
            values.extend([""] * (len(headers) - len(values)))
        if not any(values):
            continue
        records.append(dict(zip(headers, values, strict=False)))
    if not records:
        return pd.DataFrame(columns=headers)
    return pd.DataFrame.from_records(records, columns=headers)


def _project(
    frame: pd.DataFrame,
    scan: SheetScan,
    bindings: list[FieldBinding],
    options: MergeOptions,
    fill_missing: bool,
) -> pd.DataFrame:
    data: dict[str, list[str]] = {}
    width = len(frame)
    for binding in bindings:
        if not binding.enabled:
            continue
        source_column = binding.sources.get(scan.key, "")
        if source_column and source_column in frame.columns:
            data[binding.output_name] = frame[source_column].astype(str).tolist()
        elif fill_missing or binding.is_key:
            data[binding.output_name] = [""] * width
    result = pd.DataFrame(data)
    if fill_missing:
        if options.add_source_file:
            result.insert(0, "来源文件", [scan.ref.path.name] * len(result))
        if options.add_source_sheet:
            insert_at = 1 if options.add_source_file else 0
            result.insert(insert_at, "来源工作表", [scan.ref.sheet_name] * len(result))
    elif options.mode == "join":
        if options.add_source_file:
            result.insert(0, f"来源文件_{scan.ref.path.stem}", [scan.ref.path.name] * len(result))
        if options.add_source_sheet:
            insert_at = 1 if options.add_source_file else 0
            result.insert(insert_at, f"来源工作表_{scan.ref.path.stem}", [scan.ref.sheet_name] * len(result))
    if options.skip_empty_rows and not result.empty:
        value_cols = [column for column in result.columns if column not in {"来源文件", "来源工作表"}]
        if value_cols:
            mask = result[value_cols].apply(lambda row: any(str(item).strip() for item in row), axis=1)
            result = result.loc[mask].reset_index(drop=True)
    return result


def _join_frames(frames: list[pd.DataFrame], keys: list[str], how: str, warnings: list[MergeWarning]) -> pd.DataFrame:
    if not frames:
        return pd.DataFrame()
    current = frames[0]
    for index, right in enumerate(frames[1:], start=2):
        missing = [key for key in keys if key not in current.columns or key not in right.columns]
        if missing:
            raise ValueError(f"第 {index} 张表缺少关键字段：{'、'.join(missing)}")
        left_dup = current.duplicated(subset=keys).sum()
        right_dup = right.duplicated(subset=keys).sum()
        if left_dup:
            warnings.append(MergeWarning("合并", f"左侧表关键字段有 {int(left_dup)} 行重复，关联后行数可能变多"))
        if right_dup:
            warnings.append(MergeWarning("合并", f"第 {index} 张表关键字段有 {int(right_dup)} 行重复，关联后行数可能变多"))
        overlap = [column for column in right.columns if column in current.columns and column not in keys]
        if overlap:
            right = right.rename(columns={column: f"{column}_{index}" for column in overlap})
        current = current.merge(right, on=keys, how=how)
    return current


def run_merge(scans: list[SheetScan], bindings: list[FieldBinding], options: MergeOptions) -> MergeResult:
    usable = [scan for scan in scans if not scan.error]
    skipped = [MergeWarning(scan.label, scan.error or "已跳过") for scan in scans if scan.error]
    if not usable:
        raise ValueError("没有可合并的工作表")

    enabled = [item for item in bindings if item.enabled]
    if not enabled:
        raise ValueError("请至少勾选一个字段")

    keys = [item.output_name for item in enabled if item.is_key]
    if options.mode == "join" and not keys:
        raise ValueError("横向关联需要至少勾选一个关键字段")

    warnings: list[MergeWarning] = []
    projected: list[pd.DataFrame] = []
    for scan in usable:
        frame = _load_frame(scan)
        projected.append(_project(frame, scan, enabled, options, fill_missing=options.mode != "join"))

    if options.mode == "join":
        result = _join_frames(projected, keys, options.join_how, warnings)
    else:
        result = pd.concat(projected, ignore_index=True, sort=False)

    if options.drop_duplicates and not result.empty:
        before = len(result)
        result = result.drop_duplicates().reset_index(drop=True)
        removed = before - len(result)
        if removed:
            warnings.append(MergeWarning("合并", f"已去掉 {removed} 行完全重复的记录"))

    result = result.fillna("")
    return MergeResult(
        frame=result,
        rows=len(result),
        columns=list(result.columns),
        source_count=len(usable),
        warnings=warnings,
        skipped=skipped,
    )


def refs_from_scans(scans: list[SheetScan]) -> list[SheetRef]:
    return [scan.ref for scan in scans]
