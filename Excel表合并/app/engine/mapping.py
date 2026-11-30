from __future__ import annotations

import re
import unicodedata

from .models import FieldBinding, SheetScan

_SPACE_RE = re.compile(r"[\s\u3000]+")
_PAREN_RE = re.compile(r"[（(][^）)]*[）)]")
_PUNCT_RE = re.compile(r"[^\w\u4e00-\u9fff]+", re.UNICODE)

ALIAS_GROUPS: tuple[frozenset[str], ...] = (
    frozenset({"姓名", "名字", "员工姓名", "客户名称", "名称", "name"}),
    frozenset({"金额", "合计", "销售额", "销售金额", "发生额", "amount", "amt"}),
    frozenset({"数量", "件数", "销售数量", "qty", "quantity"}),
    frozenset({"商品", "品名", "商品名称", "项目", "产品", "item"}),
    frozenset({"日期", "业务日期", "发生日期", "单据日期", "date"}),
    frozenset({"单号", "单据号", "编号", "订单号", "id", "code"}),
    frozenset({"门店", "店铺", "店名", "网点"}),
    frozenset({"备注", "说明", "note", "memo"}),
)


def normalize_header(value: object) -> str:
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value)).strip()
    text = _SPACE_RE.sub("", text)
    return text


def match_key(value: object) -> str:
    text = normalize_header(value)
    text = _PAREN_RE.sub("", text)
    text = _PUNCT_RE.sub("", text)
    return text.casefold()


def _alias_key(token: str) -> str | None:
    for group in ALIAS_GROUPS:
        if token in group or token.casefold() in group:
            return next(iter(sorted(group)))
    return None


def unique_headers(raw: list[object]) -> list[str]:
    seen: dict[str, int] = {}
    result: list[str] = []
    unnamed = 0
    for item in raw:
        name = str(item).strip() if item is not None else ""
        if not name:
            unnamed += 1
            name = f"未命名列{unnamed}"
        count = seen.get(name, 0) + 1
        seen[name] = count
        result.append(name if count == 1 else f"{name}_{count}")
    return result


def _best_source_column(output_name: str, headers: list[str]) -> str:
    target = match_key(output_name)
    target_alias = _alias_key(target)
    exact = ""
    alias = ""
    contains = ""
    for header in headers:
        key = match_key(header)
        if not key:
            continue
        if key == target:
            exact = header
            break
        if target_alias and (_alias_key(key) == target_alias):
            alias = alias or header
        elif target and (target in key or key in target):
            contains = contains or header
    return exact or alias or contains


def suggest_bindings(scans: list[SheetScan]) -> list[FieldBinding]:
    ordered: list[str] = []
    seen: set[str] = set()
    for scan in scans:
        if scan.error:
            continue
        for header in scan.headers:
            token = match_key(header) or header
            alias = _alias_key(token) or token
            if alias not in seen:
                seen.add(alias)
                ordered.append(header)

    bindings: list[FieldBinding] = []
    for output_name in ordered:
        sources: dict[str, str] = {}
        mapped = 0
        for scan in scans:
            if scan.error:
                continue
            column = _best_source_column(output_name, scan.headers)
            sources[scan.key] = column
            if column:
                mapped += 1
        bindings.append(
            FieldBinding(
                output_name=output_name,
                enabled=mapped > 0,
                is_key=False,
                sources=sources,
            )
        )

    bindings.sort(key=lambda item: -sum(1 for value in item.sources.values() if value))
    return bindings
