from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

MergeMode = Literal["stack", "join"]
JoinHow = Literal["left", "inner", "outer"]
SUPPORTED_SUFFIXES = {".xlsx", ".xlsm", ".csv"}
READABLE_BUT_UNSUPPORTED = {".xls", ".xlsb"}


@dataclass(frozen=True)
class SheetRef:
    path: Path
    sheet_name: str
    header_row: int = 1

    @property
    def key(self) -> str:
        return f"{self.path.resolve()}::{self.sheet_name}"

    @property
    def label(self) -> str:
        return f"{self.path.name} / {self.sheet_name}"


@dataclass
class SheetScan:
    ref: SheetRef
    headers: list[str]
    raw_headers: list[str]
    data_rows: int
    preview_rows: list[list[str]] = field(default_factory=list)
    error: str | None = None

    @property
    def key(self) -> str:
        return self.ref.key

    @property
    def label(self) -> str:
        return self.ref.label


@dataclass
class FieldBinding:
    output_name: str
    enabled: bool = True
    is_key: bool = False
    sources: dict[str, str] = field(default_factory=dict)


@dataclass
class MergeOptions:
    mode: MergeMode = "stack"
    join_how: JoinHow = "left"
    skip_empty_rows: bool = True
    add_source_file: bool = True
    add_source_sheet: bool = True
    drop_duplicates: bool = False
    output_sheet: str = "合并结果"
    preview_rows: int = 50
