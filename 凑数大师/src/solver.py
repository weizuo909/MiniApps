# -*- coding: utf-8 -*-
"""
凑数大师 — 子集和求解引擎

问题：给定 (序号, 数值) 数据域与目标值，在可配置误差下找出序号组合。
规模：支持 1 万+ 条数据，通过多策略分层求解控制算力。

参考开源 / 经典算法：
- trevphil/subsetsum (Horowitz–Sahni meet-in-the-middle)
- 经典 k-sum / 双指针
- 分支限界 DFS + 后缀和剪枝
- 动态规划 (目标规模可控时)
"""

from __future__ import annotations

import csv
import io
import random
import re
import time
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from enum import Enum
from pathlib import Path
from typing import Callable, Iterable, Iterator, List, Optional, Sequence, Tuple


APP_NAME = "凑数大师"
APP_VERSION = "1.3.0"

# 安全上限，防止超大数据拖垮内存/界面
MAX_SAFE_ITEMS = 50_000
MAX_SAFE_SOLUTIONS = 2_000
MAX_DISPLAY_HINT = 500


# ---------------------------------------------------------------------------
# 数据模型
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Item:
    """数据域中的一条记录。"""
    seq: str          # 序号（可重复展示，内部用 index 区分）
    value: float      # 原始浮点
    index: int        # 行号（0-based，唯一）
    scaled: int = 0   # 放大后的整数（cents 等）


@dataclass
class Solution:
    """一组解。"""
    indices: Tuple[int, ...]      # Item.index
    seqs: Tuple[str, ...]
    values: Tuple[float, ...]
    total: float
    diff: float                   # total - target
    strategy: str

    @property
    def count(self) -> int:
        return len(self.indices)

    def seq_text(self, sep: str = " + ") -> str:
        return sep.join(self.seqs)

    def value_text(self, sep: str = " + ") -> str:
        return sep.join(f"{v:.2f}" for v in self.values)


@dataclass
class SolveConfig:
    target: float
    tolerance: float = 0.0          # 允许 |sum - target| <= tolerance
    precision: int = 2              # 小数精度（放大 10^precision）
    max_k: int = 15                 # 组合最大项数
    min_k: int = 1                  # 组合最小项数
    max_solutions: int = 50         # 最多返回解数量
    time_limit_sec: float = 30.0    # 总时限
    allow_negative: bool = False    # 是否允许负数
    prefer_exact: bool = True       # 优先精确解
    enable_ksum: bool = True
    enable_mitm: bool = True
    enable_dfs: bool = True
    enable_dp: bool = True
    enable_closest: bool = True     # 无精确解时返回最接近组合
    mitm_max_n: int = 42            # meet-in-the-middle 候选上限
    dp_max_capacity: int = 10_000_000  # DP 容量上限（scaled，分）
    seed: int = 42


@dataclass
class SolveProgress:
    stage: str = ""
    percent: float = 0.0          # 算法阶段 0~100
    found: int = 0
    checked: int = 0
    message: str = ""
    elapsed_sec: float = 0.0       # 已用时
    time_limit_sec: float = 0.0    # 时限
    time_percent: float = 0.0      # 时间进度 0~100


@dataclass
class SolveResult:
    solutions: List[Solution] = field(default_factory=list)
    elapsed_sec: float = 0.0
    strategies_used: List[str] = field(default_factory=list)
    candidates: int = 0
    filtered_out: int = 0
    stopped_reason: str = "done"  # done / limit / timeout / cancelled
    notes: List[str] = field(default_factory=list)


ProgressCb = Callable[[SolveProgress], None]
CancelCb = Callable[[], bool]


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------

def scale_value(v: float, precision: int) -> int:
    q = Decimal("1").scaleb(-precision)  # 10^-precision
    d = Decimal(str(v)).quantize(q, rounding=ROUND_HALF_UP)
    return int(d * (10 ** precision))


def unscale_value(s: int, precision: int) -> float:
    return float(Decimal(s) / (Decimal(10) ** precision))


def parse_number(text: str) -> Optional[float]:
    """解析金额/目标值：支持千分位、中文逗号、空格、货币符、会计括号负数。"""
    if text is None:
        return None
    s = str(text).strip()
    if not s or s in {"-", "—", "N/A", "null", "None"}:
        return None
    # 会计负数 (1,234.56) / （123）
    if (s.startswith("(") and s.endswith(")")) or (s.startswith("（") and s.endswith("）")):
        s = "-" + s[1:-1]
    # 去掉货币、空白、千分位（含中文逗号/窄空格）
    s = (
        s.replace("¥", "")
        .replace("￥", "")
        .replace("$", "")
        .replace(",", "")
        .replace("，", "")
        .replace(" ", "")
        .replace("\u00a0", "")
        .replace("\u202f", "")
        .replace("'", "")
        .replace("’", "")
    )
    if not s or s == "-":
        return None
    try:
        return float(Decimal(s))
    except (InvalidOperation, ValueError):
        return None


def detect_precision(text: str, default: int = 2) -> int:
    """从输入字面量推断小数位数（用于目标值 2008.3 → 至少 1 位，默认仍按配置）。"""
    s = str(text).strip().replace(",", "").replace("，", "")
    if "." not in s:
        return default
    frac = s.split(".", 1)[-1]
    frac = re.sub(r"\D", "", frac)
    if not frac:
        return default
    return max(default, min(6, len(frac)))


_SPLIT_RE = re.compile(r"[\t,;，；|]+|\s{2,}")
_TARGET_LINE_RE = re.compile(
    r"目标\s*值?\s*[:：]\s*(.+)$", re.IGNORECASE
)
_DOMAIN_LINE_RE = re.compile(r"数据域|候选|明细|清单", re.IGNORECASE)


@dataclass
class ParsedDocument:
    """支持「目标值 + 数据域」整文件。"""
    items: List[Item]
    target: Optional[float] = None
    target_text: str = ""
    notes: List[str] = field(default_factory=list)


def parse_combo_document(text: str) -> ParsedDocument:
    """
    解析用户实务文本：
      目标值：2,008.3
      数据域如下：
      19\\t1,778.93
      2\\t          ← 空金额行跳过
    """
    notes: List[str] = []
    target: Optional[float] = None
    target_text = ""
    body_lines: List[str] = []

    if not text or not text.strip():
        return ParsedDocument(items=[], notes=["空文本"])

    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw_line.strip()
        if not line:
            continue
        m = _TARGET_LINE_RE.search(line)
        if m:
            target_text = m.group(1).strip()
            target = parse_number(target_text)
            notes.append(f"识别目标值：{target_text} → {target}")
            continue
        if _DOMAIN_LINE_RE.search(line) and parse_number(line) is None:
            notes.append(f"跳过说明行：{line[:40]}")
            continue
        # 过滤纯说明
        if line.startswith("#") or line.startswith("//"):
            continue
        body_lines.append(raw_line.rstrip())

    items = parse_data_text("\n".join(body_lines))
    notes.append(f"解析数据域 {len(items)} 条有效记录")
    return ParsedDocument(items=items, target=target, target_text=target_text, notes=notes)


def parse_data_text(text: str) -> List[Item]:
    """
    解析粘贴/文本数据。
    支持：
      序号\\t数值（数值可含千分位 1,778.93）
      序号 数值
      仅数值（自动 1..n 序号）
      空金额行跳过（如 2\\t ）
      表头行自动跳过
    """
    items: List[Item] = []
    if not text or not text.strip():
        return items

    raw_lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    lines = [ln.rstrip() for ln in raw_lines]
    # 保留有内容的行（允许 "2\\t" 以便识别空金额）
    nonempty = [ln for ln in lines if ln.strip()]
    if not nonempty:
        return items

    # 检测表头
    start = 0
    first_parts = _split_line(nonempty[0])
    if first_parts:
        joined = "".join(first_parts).lower()
        header_keys = ("序号", "编号", "id", "index", "seq", "数值", "金额", "amount", "value", "数")
        if any(k in joined for k in header_keys) and (
            len(first_parts) < 2 or parse_number(first_parts[-1]) is None
        ):
            start = 1

    # 是否整体为「序号\\t金额」两列格式（空金额很多时，禁止把单独序号当数值）
    tab_rows = 0
    tab_empty_amt = 0
    for ln in nonempty[start:]:
        if "\t" in ln:
            tab_rows += 1
            parts = ln.split("\t")
            if len(parts) >= 2 and not parts[-1].strip():
                tab_empty_amt += 1
    prefer_tab_pairs = tab_rows >= 3 and tab_rows >= (len(nonempty) - start) * 0.5

    auto_seq = 1
    for line in nonempty[start:]:
        # 目标/说明行（粘贴整文件时）
        if _TARGET_LINE_RE.search(line.strip()) or (
            _DOMAIN_LINE_RE.search(line.strip()) and parse_number(line) is None
        ):
            continue

        if "\t" in line:
            parts = [p.strip() for p in line.split("\t")]
            # 去掉尾部空列后仍可能：["2", ""] 
            while parts and parts[-1] == "" and len(parts) > 1:
                # 空金额 → 跳过整行
                parts = None
                break
            if parts is None:
                continue
            parts = [p for p in parts if p != ""]
            if not parts:
                continue
            if len(parts) == 1:
                # 仅序号、无金额
                if prefer_tab_pairs:
                    continue
                val = parse_number(parts[0])
                if val is None:
                    continue
                seq = str(auto_seq)
                auto_seq += 1
            else:
                val = parse_number(parts[-1])
                if val is None:
                    continue
                seq = parts[0] if len(parts) == 2 else " ".join(parts[:-1])
                if not seq:
                    seq = str(auto_seq)
                    auto_seq += 1
            items.append(Item(seq=seq, value=val, index=len(items)))
            continue

        parts = _split_line(line)
        if not parts:
            continue
        if len(parts) == 1:
            # 单独一个 token：仅当不像「纯序号行」时作为数值
            val = parse_number(parts[0])
            if val is None:
                continue
            if prefer_tab_pairs and re.fullmatch(r"\d+", parts[0].strip()):
                # 在序号表语境下，单独数字更可能是空金额的序号残留
                continue
            seq = str(auto_seq)
            auto_seq += 1
        else:
            val = parse_number(parts[-1])
            if val is None:
                val = parse_number(line)
                if val is None:
                    continue
                seq = str(auto_seq)
                auto_seq += 1
            else:
                seq = parts[0].strip() if len(parts) == 2 else " ".join(parts[:-1]).strip()
                if not seq:
                    seq = str(auto_seq)
                    auto_seq += 1
        items.append(Item(seq=seq, value=val, index=len(items)))
    return items


def _split_line(line: str) -> List[str]:
    """
    拆分一行。注意：金额千分位逗号不可当 CSV 分隔符。
    优先 Tab；逗号仅在「非千分位形态」时拆分。
    """
    line = line.strip()
    if not line:
        return []
    if "\t" in line:
        return [p.strip() for p in line.split("\t")]
    # 形如 19 1,778.93 或 19  1778.93
    tokens = line.split()
    if len(tokens) >= 2 and parse_number(tokens[-1]) is not None:
        return [" ".join(tokens[:-1]), tokens[-1]]
    # CSV：仅当逗号两侧不像千分位时（简单启发：拆成 2 段且末段是数）
    if "," in line or "，" in line:
        # 若整行能 parse 成一个数（含千分位），当作单值
        if parse_number(line) is not None and not re.search(r"[A-Za-z\u4e00-\u9fff]", line):
            # 可能是纯数值行 1,778.93
            # 但「目标值：2,008.3」含中文，不会进这里
            pass
        # 尝试：最后一个逗号分段（金额在最后，序号在前且序号不含逗号）
        for sep in (",", "，"):
            if sep not in line:
                continue
            # 从右侧找「金额」：用正则 序号 + 分隔 + 金额
            m = re.match(
                r"^(.+?)[,，](\s*-?\d{1,3}(?:,\d{3})*(?:\.\d+)?\s*)$",
                line,
            )
            if m and parse_number(m.group(2)) is not None:
                return [m.group(1).strip(), m.group(2).strip()]
            # 无千分位的简单 CSV: a,b
            parts = [p.strip() for p in re.split(r"[,，]", line) if p.strip() != ""]
            if len(parts) == 2 and parse_number(parts[1]) is not None:
                # 避免把 2,008.3 拆成 2 和 008.3：若 part0 是短整数且 part1 像小数续写
                if re.fullmatch(r"\d{1,3}", parts[0]) and re.fullmatch(
                    r"\d{3}(\.\d+)?", parts[1]
                ):
                    # 更像千分位
                    return [line]
                return parts
    if ";" in line or "；" in line:
        return [p.strip() for p in re.split(r"[;；]", line) if p.strip() != ""]
    if "|" in line:
        return [p.strip() for p in line.split("|") if p.strip() != ""]
    return tokens if tokens else [line]


def load_from_csv(path: Path, encoding: str = "utf-8-sig") -> ParsedDocument:
    raw = path.read_bytes()
    text = None
    for enc in (encoding, "utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw.decode("utf-8", errors="replace")
    return parse_combo_document(text)


def load_from_excel(path: Path) -> ParsedDocument:
    try:
        import openpyxl
    except ImportError as e:
        raise RuntimeError("需要安装 openpyxl 才能读取 Excel") from e

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb.active
    rows: List[str] = []
    for row in ws.iter_rows(values_only=True):
        cells = ["" if c is None else str(c).strip() for c in row]
        # 保留两列结构（即使金额空）
        if not any(cells):
            continue
        if len(cells) == 1:
            rows.append(cells[0])
        else:
            rows.append(f"{cells[0]}\t{cells[-1]}")
    wb.close()
    return parse_combo_document("\n".join(rows))


def load_data_file(path: str | Path) -> ParsedDocument:
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix in {".xlsx", ".xlsm", ".xltx", ".xltm"}:
        return load_from_excel(p)
    if suffix in {".csv", ".txt", ".tsv"}:
        return load_from_csv(p)
    # 尝试按文本
    return load_from_csv(p)


# ---------------------------------------------------------------------------
# 求解器
# ---------------------------------------------------------------------------

class SubsetSumSolver:
    """多策略子集和求解器。"""

    def __init__(
        self,
        items: Sequence[Item],
        config: SolveConfig,
        on_progress: Optional[ProgressCb] = None,
        should_cancel: Optional[CancelCb] = None,
        yield_sleep: float = 0.0,
    ):
        # 超大输入保护
        raw = list(items)
        if len(raw) > MAX_SAFE_ITEMS:
            raw = raw[:MAX_SAFE_ITEMS]
        self.raw_items = raw
        self.cfg = config
        # 解数硬顶
        if self.cfg.max_solutions > MAX_SAFE_SOLUTIONS:
            self.cfg.max_solutions = MAX_SAFE_SOLUTIONS
        self.on_progress = on_progress or (lambda p: None)
        self.should_cancel = should_cancel or (lambda: False)
        # 独立进程求解时 yield_sleep=0（不共享 GIL，无需 sleep）
        self._yield_sleep = max(0.0, float(yield_sleep))

        self._t0 = 0.0
        self._solutions: List[Solution] = []
        self._seen: set[Tuple[int, ...]] = set()
        self._checked = 0
        self.notes: List[str] = []
        self.strategies_used: List[str] = []
        self._last_progress_t = 0.0
        self._last_yield_t = 0.0
        self._progress_min_interval = 0.12
        self._yield_interval = 0.08
        self._stage_name = "预处理"
        self._stage_pct = 1.0

        # 预处理后的候选
        self.candidates: List[Item] = []
        self.filtered_out = 0

    # ---- 时限 / 取消 ----
    def _elapsed(self) -> float:
        return time.perf_counter() - self._t0

    def _timeout(self) -> bool:
        return self._elapsed() >= self.cfg.time_limit_sec

    def _ui_yield(self, message: str = "") -> None:
        """周期性上报进度；仅在同进程 UI 模式下 sleep 让出 GIL。"""
        now = time.perf_counter()
        if (now - self._last_yield_t) < self._yield_interval:
            return
        self._last_yield_t = now
        if self._yield_sleep > 0:
            time.sleep(self._yield_sleep)
        msg = message or f"已检查 {self._checked:,} · 已找到 {len(self._solutions)}"
        self._progress(self._stage_name, self._stage_pct, msg, force=True)

    def _stop(self) -> bool:
        self._ui_yield()
        return self.should_cancel() or self._timeout() or self._full()

    def _full(self) -> bool:
        return len(self._solutions) >= self.cfg.max_solutions

    def _progress(
        self, stage: str, percent: float, message: str = "", *, force: bool = False
    ):
        """进度回调；force 或阶段变化时立即推送。"""
        if stage:
            self._stage_name = stage
        self._stage_pct = max(0.0, min(100.0, percent))
        now = time.perf_counter()
        if (
            not force
            and (now - self._last_progress_t) < self._progress_min_interval
            and percent < 99.5
        ):
            return
        self._last_progress_t = now
        elapsed = self._elapsed() if self._t0 else 0.0
        limit = max(0.001, float(self.cfg.time_limit_sec))
        time_pct = min(100.0, 100.0 * elapsed / limit)
        try:
            self.on_progress(
                SolveProgress(
                    stage=self._stage_name,
                    percent=self._stage_pct,
                    found=len(self._solutions),
                    checked=self._checked,
                    message=(message or "")[:120],
                    elapsed_sec=elapsed,
                    time_limit_sec=limit,
                    time_percent=time_pct,
                )
            )
        except Exception:
            pass
        if force and self._yield_sleep > 0:
            time.sleep(0.001)

    def _add_solution(self, idxs: Sequence[int], strategy: str) -> bool:
        """idxs 为 candidates 内下标。返回是否已满。"""
        key = tuple(sorted(self.candidates[i].index for i in idxs))
        if key in self._seen:
            return self._full()
        self._seen.add(key)

        picked = [self.candidates[i] for i in idxs]
        # 保持原始顺序（按 index）
        picked.sort(key=lambda x: x.index)
        total_scaled = sum(p.scaled for p in picked)
        total = unscale_value(total_scaled, self.cfg.precision)
        target = self.cfg.target
        sol = Solution(
            indices=tuple(p.index for p in picked),
            seqs=tuple(p.seq for p in picked),
            values=tuple(p.value for p in picked),
            total=total,
            diff=round(total - target, self.cfg.precision + 2),
            strategy=strategy,
        )
        self._solutions.append(sol)
        return self._full()

    # ---- 预处理 ----
    def _prepare(self) -> None:
        prec = self.cfg.precision
        target_s = scale_value(self.cfg.target, prec)
        tol_s = scale_value(self.cfg.tolerance, prec)
        # 单项上界：超过 target+tol 的（正数）可剔除
        upper = target_s + tol_s

        prepared: List[Item] = []
        n_raw = len(self.raw_items)
        for i, it in enumerate(self.raw_items):
            if i % 2000 == 0:
                self._checked = i
                self._stage_name = "预处理"
                self._stage_pct = min(8.0, 1.0 + 7.0 * i / max(1, n_raw))
                self._ui_yield(f"过滤数据 {i:,}/{n_raw:,}")
            sc = scale_value(it.value, prec)
            if not self.cfg.allow_negative and sc < 0:
                self.filtered_out += 1
                continue
            if sc == 0:
                self.filtered_out += 1
                continue
            if sc > 0 and sc > upper and not self.cfg.allow_negative:
                self.filtered_out += 1
                continue
            prepared.append(Item(seq=it.seq, value=it.value, index=it.index, scaled=sc))

        # 按绝对值降序，利于剪枝
        prepared.sort(key=lambda x: abs(x.scaled), reverse=True)
        self.candidates = prepared
        self._target_s = target_s
        self._tol_s = tol_s
        self._upper = upper

        self.notes.append(
            f"数据 {len(self.raw_items)} 条 → 候选 {len(self.candidates)} 条"
            f"（过滤 {self.filtered_out}），目标缩放={target_s}，容差缩放={tol_s}"
        )

    def _in_tol(self, s: int) -> bool:
        return abs(s - self._target_s) <= self._tol_s

    @staticmethod
    def _diversify_solutions(
        solutions: List[Solution], max_n: int
    ) -> List[Solution]:
        """
        结果多样化（解决 19+36+49+54 被挤掉的问题）：
        - 对每个 k、每个「最大金额锚点」保留足够多条补齐组合
        - 大额锚点优先，且同一锚点下保留最多 30 条（覆盖该锚点第 10 个解）
        """
        if len(solutions) <= max_n:
            return list(solutions)
        from collections import defaultdict

        by_k: dict[int, List[Solution]] = defaultdict(list)
        for s in solutions:
            by_k[s.count].append(s)

        picked: List[Solution] = []
        seen: set[Tuple[int, ...]] = set()

        def add_sol(s: Solution) -> None:
            if s.indices in seen:
                return
            seen.add(s.indices)
            picked.append(s)

        # ---- 强制保留：每个 (k, 锚点金额) 下多条解 ----
        for k in sorted(by_k.keys()):
            group = by_k[k]
            by_anchor: dict[float, List[Solution]] = defaultdict(list)
            for s in group:
                anchor = round(max(s.values), 4) if s.values else 0.0
                by_anchor[anchor].append(s)
            # 每个锚点多留，4 项留 30 条以覆盖「第 10 组」类正解
            keep_n = 30 if k >= 4 else 10
            for ak in sorted(by_anchor.keys(), reverse=True):
                for s in by_anchor[ak][:keep_n]:
                    add_sol(s)

        # 若仍不足 max_n，按原序补
        if len(picked) < max_n:
            for s in solutions:
                add_sol(s)
                if len(picked) >= max_n:
                    break

        picked.sort(
            key=lambda s: (
                abs(s.diff),
                s.count,
                -max(s.values) if s.values else 0,
                s.seq_text(),
            )
        )
        # 超过 max_n：优先「大额 4 项锚点 × 多条补齐」
        # 例如锚点 1778.93 下第 10 组 19+36+49+54 必须能留下
        if len(picked) > max_n:
            buckets: dict[Tuple[int, float], List[Solution]] = defaultdict(list)
            for s in picked:
                akey = (s.count, round(max(s.values), 4) if s.values else 0.0)
                buckets[akey].append(s)
            four_keys = sorted(
                [k for k in buckets if k[0] >= 4],
                key=lambda k: -k[1],
            )
            other_keys = sorted(
                [k for k in buckets if k[0] < 4],
                key=lambda k: -k[1],
            )
            final: List[Solution] = []
            seen_f: set[Tuple[int, ...]] = set()

            def take_from(k: Tuple[int, float], depth: int) -> None:
                for s in buckets[k][:depth]:
                    if s.indices in seen_f:
                        continue
                    if len(final) >= max_n:
                        return
                    seen_f.add(s.indices)
                    final.append(s)

            # 预算：把 max_n 的 75% 给头部大额 4 项锚点（每锚点最多 15 条）
            budget_four = max(max_n * 3 // 4, max_n - 20)
            n_head = max(1, min(len(four_keys), max(8, budget_four // 15)))
            per_head = max(15, budget_four // n_head)  # ≥15，确保第 10 组在内
            for k in four_keys[:n_head]:
                take_from(k, per_head)
            # 其余 4 项锚点各 1 条
            for k in four_keys[n_head:]:
                take_from(k, 1)
            # 3 项及以下
            for k in other_keys:
                take_from(k, 3)
            # 仍有空位则按原序补
            if len(final) < max_n:
                for s in picked:
                    if len(final) >= max_n:
                        break
                    if s.indices in seen_f:
                        continue
                    seen_f.add(s.indices)
                    final.append(s)

            picked = final[:max_n]
            picked.sort(
                key=lambda s: (
                    abs(s.diff),
                    s.count,
                    -max(s.values) if s.values else 0,
                    s.seq_text(),
                )
            )
        return picked[:max_n]
    # ---- 主入口 ----
    def solve(self) -> SolveResult:
        self._t0 = time.perf_counter()
        self._solutions.clear()
        self._seen.clear()
        self._checked = 0
        self.notes.clear()
        self.strategies_used.clear()

        self._progress("预处理", 1, "整数化 / 过滤候选…", force=True)
        if len(self.raw_items) > MAX_SAFE_ITEMS:
            self.notes.append(
                f"输入超过 {MAX_SAFE_ITEMS} 条，已截断前 {MAX_SAFE_ITEMS} 条以防崩溃"
            )
        try:
            self._prepare()
        except MemoryError:
            return SolveResult(
                solutions=[],
                elapsed_sec=self._elapsed(),
                stopped_reason="done",
                notes=self.notes + ["内存不足：请减少数据量或缩小最大项数"],
            )

        if not self.candidates:
            return SolveResult(
                solutions=[],
                elapsed_sec=self._elapsed(),
                strategies_used=[],
                candidates=0,
                filtered_out=self.filtered_out,
                stopped_reason="done",
                notes=self.notes + ["无有效候选数据"],
            )

        # 分层策略（各阶段独立吞掉异常，避免整次崩溃）
        def _run(name: str, fn):
            if self._stop():
                return
            try:
                fn()
            except MemoryError:
                self.notes.append(f"{name}：内存不足，已跳过")
            except Exception as e:
                self.notes.append(f"{name}：异常已跳过 ({type(e).__name__})")

        if self.cfg.min_k <= 1 <= self.cfg.max_k:
            _run("single", self._strategy_single)
        if not self._stop() and self.cfg.enable_ksum and self.cfg.max_k >= 2:
            _run("k-sum", self._strategy_ksum)
        if not self._stop() and self.cfg.enable_dp and self.cfg.max_k >= 1:
            _run("dp", self._strategy_dp)
        if not self._stop() and self.cfg.enable_mitm and self.cfg.max_k >= 2:
            _run("mitm", self._strategy_mitm)
        if not self._stop() and self.cfg.enable_dfs and self.cfg.max_k >= 2:
            _run("dfs", self._strategy_dfs)
        if not self._solutions and not self.should_cancel() and not self._timeout():
            if self.cfg.enable_dp:
                old_k = self.cfg.max_k
                self.cfg.max_k = max(old_k, 30)
                self.notes.append(f"无解，放宽最大项数 {old_k}→{self.cfg.max_k} 再搜")
                _run("dp-retry", self._strategy_dp)
                self.cfg.max_k = old_k
            if not self._solutions and self.cfg.enable_closest:
                _run("closest", self._strategy_closest)

        try:
            self._solutions.sort(
                key=lambda s: (
                    abs(s.diff),
                    s.count,
                    -max(s.values) if s.values else 0,
                    s.seq_text(),
                )
            )
            sols = self._diversify_solutions(
                self._solutions, self.cfg.max_solutions
            )
        except Exception:
            sols = self._solutions[: self.cfg.max_solutions]

        reason = "done"
        if self.should_cancel():
            reason = "cancelled"
        elif self._timeout() and len(sols) < self.cfg.max_solutions:
            reason = "timeout"
        elif len(self._solutions) >= self.cfg.max_solutions:
            reason = "limit"

        self._progress("完成", 100, f"找到 {len(sols)} 组解", force=True)

        return SolveResult(
            solutions=sols,
            elapsed_sec=self._elapsed(),
            strategies_used=list(self.strategies_used),
            candidates=len(self.candidates),
            filtered_out=self.filtered_out,
            stopped_reason=reason,
            notes=self.notes,
        )

    # ---- 策略 1：单项 ----
    def _strategy_single(self) -> None:
        self.strategies_used.append("single")
        self._progress("单项匹配", 5, "扫描精确/容差单项…")
        for i, it in enumerate(self.candidates):
            self._checked += 1
            if self._in_tol(it.scaled):
                if self._add_solution([i], "single"):
                    return
            if i % 2000 == 0 and self._stop():
                return

    # ---- 策略 2：k-sum（2/3/4…）----
    def _strategy_ksum(self) -> None:
        """
        分层 k-sum。
        不能让 2/3 项解占满配额就停——实务正解常是 4 项
        （例：19+36+49+54 = 2008.3）。
        """
        self.strategies_used.append("k-sum")
        max_k = min(self.cfg.max_k, 8)
        min_k = max(self.cfg.min_k, 2)
        per_k = max(10, min(40, self.cfg.max_solutions))

        old_max = self.cfg.max_solutions
        # 多 k 搜索期间临时抬高上限，最终再截断
        self.cfg.max_solutions = max(
            old_max, per_k * (max_k - min_k + 1) + 30
        )
        try:
            for k in range(min_k, max_k + 1):
                if self._stop():
                    return
                stop_after = len(self._solutions) + per_k
                pct = 10 + (k - 2) * 6
                self._progress("k-sum", pct, f"正在搜索 {k} 项组合…")
                if k == 2:
                    self._two_sum(stop_after=stop_after)
                elif k == 3:
                    self._three_sum(stop_after=stop_after)
                elif k == 4:
                    # 4 项必须扫过大额锚点（如 1778.93），配额要覆盖锚点数量
                    n_anchor_est = sum(
                        1
                        for it in self.candidates
                        if it.scaled >= int(self._target_s * 0.35)
                        and it.scaled <= self._upper
                    )
                    self._four_sum(
                        stop_after=len(self._solutions)
                        + max(per_k, n_anchor_est + 80)
                    )
                else:
                    self._k_sum_dfs(k, stop_after=stop_after)
        finally:
            self.cfg.max_solutions = old_max

    def _hit_k_stop(self, stop_after: Optional[int]) -> bool:
        self._ui_yield()
        if self._stop():
            return True
        if stop_after is not None and len(self._solutions) >= stop_after:
            return True
        return self._full()

    def _two_sum(self, stop_after: Optional[int] = None) -> None:
        from collections import defaultdict
        bucket: dict[int, List[int]] = defaultdict(list)
        for i, it in enumerate(self.candidates):
            bucket[it.scaled].append(i)

        for i, it in enumerate(self.candidates):
            if self._hit_k_stop(stop_after):
                return
            self._checked += 1
            need_lo = self._target_s - self._tol_s - it.scaled
            need_hi = self._target_s + self._tol_s - it.scaled
            if need_hi - need_lo > 5000:
                cand_needs = [v for v in bucket if need_lo <= v <= need_hi]
            elif need_lo == need_hi:
                cand_needs = [need_lo]
            else:
                cand_needs = range(need_lo, need_hi + 1)
            for need in cand_needs:
                js = bucket.get(need)
                if not js:
                    continue
                for j in js:
                    if j <= i:
                        continue
                    self._add_solution([i, j], "2-sum")
                    if self._hit_k_stop(stop_after):
                        return

    def _three_sum(self, stop_after: Optional[int] = None) -> None:
        arr = self.candidates
        n = len(arr)
        order = sorted(range(n), key=lambda i: arr[i].scaled)
        # 保留：大额锚点 + 接近 target/3 的项
        limit = 500 if n > 2000 else 800 if n > 500 else min(n, 1200)
        if n > limit:
            self.notes.append(f"3-sum 候选 {n} → 精选 {limit}")
            order = self._select_candidates_for_k(3, limit)
            order = sorted(order, key=lambda i: arr[i].scaled)
        vals = [arr[i].scaled for i in order]
        n = len(order)
        lo_t = self._target_s - self._tol_s
        hi_t = self._target_s + self._tol_s

        for a in range(n - 2):
            if self._hit_k_stop(stop_after):
                return
            self._checked += 1
            ia = order[a]
            if vals[a] + vals[a + 1] + vals[a + 2] > hi_t:
                break
            if vals[a] + vals[n - 2] + vals[n - 1] < lo_t:
                continue
            lo, hi = a + 1, n - 1
            while lo < hi:
                s = vals[a] + vals[lo] + vals[hi]
                if s < lo_t:
                    lo += 1
                elif s > hi_t:
                    hi -= 1
                else:
                    self._add_solution([ia, order[lo], order[hi]], "3-sum")
                    if self._hit_k_stop(stop_after):
                        return
                    lo += 1
                    hi -= 1
                    self._checked += 1

    def _four_sum(self, stop_after: Optional[int] = None) -> None:
        """
        4-sum：
        1) 大额锚点优先（如 1778.93）+ 剩余 3-sum —— 命中 19+36+49+54
        2) 再跑 O(n²) 配对哈希补全其它解
        """
        arr = self.candidates
        n = len(arr)
        lo_t = self._target_s - self._tol_s
        hi_t = self._target_s + self._tol_s

        # ---- Phase A: 大额锚点 + 3 项补齐 ----
        # 金额 > 40% 目标 的视为锚点（1778.93 / 2008.3 ≈ 88%）
        anchors = [
            i for i in range(n)
            if arr[i].scaled >= int(self._target_s * 0.35)
            and arr[i].scaled <= hi_t
        ]
        # 大额优先
        anchors.sort(key=lambda i: arr[i].scaled, reverse=True)
        others = [i for i in range(n) if i not in set(anchors)]
        # 3-sum 用的池：非锚点 + 较小锚点
        pool = others + [i for i in anchors if arr[i].scaled < int(self._target_s * 0.35)]
        if len(pool) > 500:
            pool = self._select_candidates_for_k(3, 500)

        # 每个大额锚点尽量找全补齐 3 项的组合（上限 per_anchor）
        # 过小会漏掉 19+36+49+54（该锚点下第 9 个解）
        old_max = self.cfg.max_solutions
        per_anchor = 40
        self.cfg.max_solutions = max(
            old_max,
            len(self._solutions) + max(200, len(anchors) * 8),
            2000,
        )
        try:
            for ai in anchors:
                if self._stop():
                    break
                remain_lo = lo_t - arr[ai].scaled
                remain_hi = hi_t - arr[ai].scaled
                if remain_hi < 0 and not self.cfg.allow_negative:
                    continue
                local_stop = len(self._solutions) + per_anchor
                self._three_sum_on_pool(
                    pool,
                    remain_lo,
                    remain_hi,
                    exclude={ai},
                    prefix=[ai],
                    strategy="4-sum-anchor",
                    stop_after=local_stop,
                )
                self._checked += 1
        finally:
            self.cfg.max_solutions = old_max

        if self._hit_k_stop(stop_after):
            return

        # ---- Phase B: 通用 pair 哈希（补全）----
        use = list(range(n))
        if n > 500:
            use = self._select_candidates_for_k(4, 500)
            self.notes.append(f"4-sum 候选精选 {len(use)}/{n}")
        use = sorted(use, key=lambda i: arr[i].scaled)
        m = len(use)
        vals = [arr[i].scaled for i in use]

        from collections import defaultdict
        pair_map: dict[int, List[Tuple[int, int]]] = defaultdict(list)
        for i in range(m):
            if self._hit_k_stop(stop_after):
                return
            vi = vals[i]
            for j in range(i + 1, m):
                s = vi + vals[j]
                if s > hi_t and not self.cfg.allow_negative:
                    break
                pair_map[s].append((i, j))
            self._checked += 1

        for s1, list1 in pair_map.items():
            if self._hit_k_stop(stop_after):
                return
            for need in range(lo_t - s1, hi_t - s1 + 1):
                list2 = pair_map.get(need)
                if not list2:
                    continue
                for i, j in list1:
                    for p, q in list2:
                        if not (i < p and len({i, j, p, q}) == 4):
                            continue
                        real = [use[t] for t in (i, j, p, q)]
                        self._add_solution(real, "4-sum")
                        if self._hit_k_stop(stop_after):
                            return
            self._checked += 1

    def _three_sum_on_pool(
        self,
        pool: List[int],
        remain_lo: int,
        remain_hi: int,
        exclude: set,
        prefix: List[int],
        strategy: str,
        stop_after: Optional[int] = None,
    ) -> None:
        """在 pool 上对目标和 [remain_lo, remain_hi] 做 3-sum，拼上 prefix。"""
        arr = self.candidates
        order = sorted(
            [i for i in pool if i not in exclude],
            key=lambda i: arr[i].scaled,
        )
        if len(order) > 400:
            # 按接近 remain/3 精选
            mid = (remain_lo + remain_hi) // 2 // 3
            order = sorted(order, key=lambda i: abs(arr[i].scaled - mid))[:400]
            order = sorted(order, key=lambda i: arr[i].scaled)
        vals = [arr[i].scaled for i in order]
        n = len(order)
        if n < 3:
            return
        for a in range(n - 2):
            if self._hit_k_stop(stop_after):
                return
            if vals[a] + vals[a + 1] + vals[a + 2] > remain_hi:
                break
            if vals[a] + vals[n - 2] + vals[n - 1] < remain_lo:
                continue
            lo, hi = a + 1, n - 1
            while lo < hi:
                s = vals[a] + vals[lo] + vals[hi]
                if s < remain_lo:
                    lo += 1
                elif s > remain_hi:
                    hi -= 1
                else:
                    idxs = prefix + [order[a], order[lo], order[hi]]
                    self._add_solution(idxs, strategy)
                    if self._hit_k_stop(stop_after):
                        return
                    lo += 1
                    hi -= 1

    def _select_candidates_for_k(self, k: int, limit: int) -> List[int]:
        """
        精选候选：大额锚点 + 中额 + 小额尾差，避免只按 target/k 丢掉 1778 这类数。
        """
        arr = self.candidates
        n = len(arr)
        if n <= limit:
            return list(range(n))
        t = self._target_s
        scored: List[Tuple[float, int]] = []
        for i, it in enumerate(arr):
            v = abs(it.scaled)
            # 大额锚点（> target*0.4）高优先级
            if v >= t * 0.4:
                score = 0 + abs(v - t * 0.7) / max(t, 1)
            elif v >= t / max(k, 1) * 0.5:
                score = 100 + abs(v - t / k) / max(t, 1)
            else:
                score = 200 + abs(v - t / (k * 2)) / max(t, 1)
            scored.append((score, i))
        scored.sort()
        picked = [i for _, i in scored[:limit]]
        return picked

    def _k_sum_dfs(self, k: int, stop_after: Optional[int] = None) -> None:
        """小 k 的组合枚举 + 剪枝。"""
        arr = self.candidates
        n = len(arr)
        max_n_for_k = {5: 80, 6: 55, 7: 45, 8: 40}.get(k, 35)
        if n > max_n_for_k:
            self.notes.append(f"{k}-sum 候选精选至 {max_n_for_k}（原 {n}）")
            use = self._select_candidates_for_k(k, max_n_for_k)
            use = sorted(use, key=lambda i: arr[i].scaled)
        else:
            use = sorted(range(n), key=lambda i: arr[i].scaled)

        vals = [arr[i].scaled for i in use]
        m = len(use)
        suffix = [0] * (m + 1)
        for i in range(m - 1, -1, -1):
            suffix[i] = suffix[i + 1] + max(vals[i], 0)

        path: List[int] = []

        def dfs(start: int, remain_k: int, remain_sum_lo: int, remain_sum_hi: int):
            if self._hit_k_stop(stop_after):
                return
            if remain_k == 0:
                if remain_sum_lo <= 0 <= remain_sum_hi:
                    real = [use[p] for p in path]
                    self._add_solution(real, f"{k}-sum")
                return
            for i in range(start, m - remain_k + 1):
                if self._hit_k_stop(stop_after):
                    return
                v = vals[i]
                if v > remain_sum_hi and v > 0 and not self.cfg.allow_negative:
                    break
                if not self.cfg.allow_negative and suffix[i] < remain_sum_lo:
                    return
                path.append(i)
                self._checked += 1
                dfs(i + 1, remain_k - 1, remain_sum_lo - v, remain_sum_hi - v)
                path.pop()

        lo = self._target_s - self._tol_s
        hi = self._target_s + self._tol_s
        dfs(0, k, lo, hi)

    # ---- 策略 3：Meet-in-the-Middle ----
    def _strategy_mitm(self) -> None:
        """
        Horowitz–Sahni：将集合一分为二，枚举子集和后双指针合并。
        适合候选数 ≤ mitm_max_n（默认 40）时找任意项数组合。
        """
        n = len(self.candidates)
        max_n = self.cfg.mitm_max_n
        if n > max_n:
            # 选取最有希望的 max_n 个：值最接近 target/k 中位数附近 + 大额
            self.notes.append(f"MITM 候选截断 {n} → {max_n}")
            scored = list(range(n))
            scored.sort(
                key=lambda i: (
                    0 if self.candidates[i].scaled <= self._upper else 1,
                    abs(self.candidates[i].scaled - self._target_s // max(2, self.cfg.max_k // 2)),
                )
            )
            pick = scored[:max_n]
        else:
            pick = list(range(n))

        if len(pick) < 2:
            return

        self.strategies_used.append("meet-in-middle")
        self._progress("折半枚举", 45, f"Meet-in-the-Middle（n={len(pick)}）…")

        mid = len(pick) // 2
        left = pick[:mid]
        right = pick[mid:]

        left_sums = self._enum_subset_sums(left)
        if self._stop():
            return
        right_sums = self._enum_subset_sums(right)
        if self._stop():
            return

        # right 按 sum 排序
        right_sums.sort(key=lambda x: x[0])
        r_vals = [x[0] for x in right_sums]

        import bisect

        for sL, maskL in left_sums:
            if self._stop():
                return
            self._checked += 1
            need_lo = self._target_s - self._tol_s - sL
            need_hi = self._target_s + self._tol_s - sL
            lo = bisect.bisect_left(r_vals, need_lo)
            hi = bisect.bisect_right(r_vals, need_hi)
            for j in range(lo, hi):
                sR, maskR = right_sums[j]
                # 合并 mask → 真实候选下标
                idxs = []
                for bit, ci in enumerate(left):
                    if maskL & (1 << bit):
                        idxs.append(ci)
                for bit, ci in enumerate(right):
                    if maskR & (1 << bit):
                        idxs.append(ci)
                k = len(idxs)
                if k < self.cfg.min_k or k > self.cfg.max_k:
                    continue
                if self._add_solution(idxs, "meet-in-middle"):
                    return
                if self._full():
                    return

    def _enum_subset_sums(self, indices: List[int]) -> List[Tuple[int, int]]:
        """返回 (subset_sum, bitmask) 列表。含空集。"""
        n = len(indices)
        out: List[Tuple[int, int]] = []
        total = 1 << n
        # 限制：2^20 = 1M
        if n > 20:
            n = 20
            indices = indices[:20]
            total = 1 << n
            self.notes.append("MITM 单侧超过 20，截断")
        for mask in range(total):
            if mask % 4096 == 0 and self._stop():
                break
            s = 0
            bits = 0
            ok = True
            for b in range(n):
                if mask & (1 << b):
                    s += self.candidates[indices[b]].scaled
                    bits += 1
                    if bits > self.cfg.max_k:
                        ok = False
                        break
                    if not self.cfg.allow_negative and s > self._upper:
                        ok = False
                        break
            if not ok and bits > self.cfg.max_k:
                continue
            if ok:
                out.append((s, mask))
            self._checked += 1
        return out

    # ---- 策略 4：Python int bitset DP ----
    def _strategy_dp(self) -> None:
        """
        用 Python 任意精度整数作 bitset 做 0-1 背包。
        对目标 2008.30（缩放 200830）、候选数百条非常合适。
        """
        if self.cfg.allow_negative:
            return
        if len(self._solutions) >= self.cfg.max_solutions:
            return

        cap = self._target_s + self._tol_s
        if cap <= 0 or cap > self.cfg.dp_max_capacity:
            self.notes.append(f"跳过 DP：容量 {cap} 超限或无效")
            return

        # 打包 (scaled, cand_idx)，仅正数且 ≤ cap
        packed: List[Tuple[int, int]] = []
        for i, it in enumerate(self.candidates):
            if 0 < it.scaled <= cap:
                packed.append((it.scaled, i))
        if not packed:
            return

        self.strategies_used.append("dp-bitset")
        self._progress("动态规划", 55, f"bitset DP n={len(packed)} cap={cap}…")

        mask = (1 << (cap + 1)) - 1
        bits = 1  # sum=0 可达
        for idx, (v, _ci) in enumerate(packed):
            if self._stop():
                return
            bits = (bits | (bits << v)) & mask
            self._checked += 1
            if idx % 20 == 0:
                self._stage_pct = 55 + 20 * idx / max(1, len(packed))
                self._progress(
                    "动态规划",
                    self._stage_pct,
                    f"bitset {idx}/{len(packed)}",
                    force=(idx % 100 == 0),
                )

        # 目标带是否可达
        hits = [
            t
            for t in range(self._target_s - self._tol_s, self._target_s + self._tol_s + 1)
            if t >= 0 and ((bits >> t) & 1)
        ]
        if not hits:
            self.notes.append("DP bitset：目标带不可达")
            return

        for t in hits:
            if self._full() or self.should_cancel() or self._timeout():
                return
            idxs = self._recover_subset(packed, t, cap)
            if idxs is None:
                continue
            k = len(idxs)
            if k < self.cfg.min_k or k > self.cfg.max_k:
                # 项数超限则尝试换还原路径：从另一半切分
                continue
            self._add_solution(idxs, "dp-bitset")

    def _recover_subset(
        self, packed: List[Tuple[int, int]], target: int, cap: int
    ) -> Optional[List[int]]:
        """从 packed 中还原一组和为 target 的候选下标（cand index）。"""
        if target == 0:
            return []
        if not packed:
            return None
        # 小规模直接枚举
        if len(packed) <= 22:
            n = len(packed)
            for mask in range(1, 1 << n):
                s = 0
                chosen: List[int] = []
                for b in range(n):
                    if mask & (1 << b):
                        s += packed[b][0]
                        chosen.append(packed[b][1])
                        if s > target:
                            break
                if s == target:
                    return chosen
            return None

        # 找最短可用前缀（按当前顺序）使 bitset 可达
        mask = (1 << (cap + 1)) - 1
        bits = 1
        prefix = 0
        for i, (v, _) in enumerate(packed):
            bits = (bits | (bits << v)) & mask
            if (bits >> target) & 1:
                prefix = i + 1
                break
        else:
            return None
        reduced = packed[:prefix]

        # 尽量删掉非必要项，压到 ≤ 36 再 MITM
        guard = 0
        while len(reduced) > 36 and guard < 200:
            guard += 1
            removed = False
            for i in range(len(reduced) - 1, -1, -1):
                trial = reduced[:i] + reduced[i + 1 :]
                if self._bitset_can(trial, target, cap):
                    reduced = trial
                    removed = True
                    break
            if not removed:
                break

        return self._mitm_recover(reduced, target)

    @staticmethod
    def _bitset_can(packed: List[Tuple[int, int]], target: int, cap: int) -> bool:
        if target == 0:
            return True
        if target < 0:
            return False
        mask = (1 << (min(cap, target) + 1)) - 1
        bits = 1
        for v, _ in packed:
            if v <= 0 or v > target:
                continue
            bits = (bits | (bits << v)) & mask
            if (bits >> target) & 1:
                return True
        return bool((bits >> target) & 1)

    def _mitm_recover(
        self, packed: List[Tuple[int, int]], target: int
    ) -> Optional[List[int]]:
        n = len(packed)
        if n == 0:
            return [] if target == 0 else None
        if n <= 22:
            for mask in range(1, 1 << n):
                s = 0
                chosen: List[int] = []
                for b in range(n):
                    if mask & (1 << b):
                        s += packed[b][0]
                        chosen.append(packed[b][1])
                        if s > target:
                            break
                if s == target:
                    return chosen
            return None
        # 单侧最多 18，避免 2^20 过慢
        if n > 36:
            packed = packed[:36]
            n = 36
        mid = n // 2
        left, right = packed[:mid], packed[mid:]
        left_map: dict[int, List[int]] = {}
        nl = min(len(left), 18)
        left = left[:nl]
        for mask in range(1 << nl):
            s = 0
            ch: List[int] = []
            for b in range(nl):
                if mask & (1 << b):
                    s += left[b][0]
                    ch.append(left[b][1])
            if s not in left_map:
                left_map[s] = ch
        nr = min(len(right), 18)
        right = right[:nr]
        for mask in range(1 << nr):
            s = 0
            ch: List[int] = []
            for b in range(nr):
                if mask & (1 << b):
                    s += right[b][0]
                    ch.append(right[b][1])
            need = target - s
            if need in left_map:
                return left_map[need] + ch
        return None
    def _strategy_closest(self) -> None:
        """无精确解时，用有限搜索找差额最小的组合。"""
        if self.cfg.allow_negative or not self.candidates:
            return
        self.strategies_used.append("closest")
        self._progress("近似搜索", 92, "寻找最接近目标的组合…")
        arr = self.candidates
        n = min(len(arr), 80)
        pick = self._select_candidates_for_k(4, n)
        vals = [(arr[i].scaled, i) for i in pick]
        best: Optional[Tuple[int, List[int]]] = None  # abs_diff, idxs
        # 限深 DFS
        max_k = min(self.cfg.max_k, 6)
        path: List[int] = []

        def dfs(start: int, cur: int, depth: int):
            nonlocal best
            if self._stop():
                return
            if depth >= self.cfg.min_k:
                diff = abs(cur - self._target_s)
                if best is None or diff < best[0]:
                    best = (diff, path[:])
            if depth >= max_k:
                return
            for i in range(start, len(vals)):
                v, ci = vals[i]
                ns = cur + v
                if ns - self._target_s > (best[0] if best else self._target_s):
                    continue
                path.append(ci)
                dfs(i + 1, ns, depth + 1)
                path.pop()

        dfs(0, 0, 0)
        if best and best[1]:
            self.notes.append(f"近似解差额(缩放)={best[0]}")
            self._add_solution(best[1], "closest")

    # ---- 策略 5：分支限界 DFS / 随机重启 ----
    def _strategy_dfs(self) -> None:
        # 已有解且候选很大时，仅做轻量随机
        n = len(self.candidates)
        if len(self._solutions) > 0 and n > 1000:
            self.notes.append("DFS 轻量模式：已有解且 n 较大")
            self.strategies_used.append("random-greedy")
            pick = list(range(min(n, 300)))
            self._random_greedy(pick, rounds=100)
            return

        self.strategies_used.append("dfs-beam")
        self._progress("深度搜索", 80, "分支限界 / 启发式搜索…")

        arr = self.candidates
        max_n = min(n, 120 if n > 500 else 200)
        pick = list(range(max_n))

        vals = [arr[i].scaled for i in pick]
        m = len(pick)
        # 后缀最小/最大（升序副本利于剪枝）— candidates 已降序
        suffix_max = [0] * (m + 1)
        for i in range(m - 1, -1, -1):
            suffix_max[i] = suffix_max[i + 1] + max(vals[i], 0)

        path: List[int] = []
        found_before = len(self._solutions)
        lo_t = self._target_s - self._tol_s
        hi_t = self._target_s + self._tol_s
        max_depth = min(self.cfg.max_k, 12)

        def dfs(start: int, cur: int, depth: int):
            if self._stop():
                return
            if depth >= self.cfg.min_k and self._in_tol(cur):
                real = [pick[p] for p in path]
                self._add_solution(real, "dfs")
                if self._full():
                    return
            if depth >= max_depth:
                return
            for i in range(start, m):
                if self._stop() or self._full():
                    return
                v = vals[i]
                ns = cur + v
                if not self.cfg.allow_negative:
                    if ns > hi_t:
                        continue
                    if ns + suffix_max[i + 1] < lo_t and not self._in_tol(ns):
                        continue
                path.append(i)
                self._checked += 1
                dfs(i + 1, ns, depth + 1)
                path.pop()
                if self._checked % 100000 == 0 and self._timeout():
                    return

        dfs(0, 0, 0)

        if not self._stop() and len(self._solutions) < self.cfg.max_solutions:
            self._random_greedy(pick, rounds=300 if found_before == len(self._solutions) else 50)

    def _random_greedy(self, pick: List[int], rounds: int = 200) -> None:
        self.strategies_used.append("random-greedy")
        rng = random.Random(self.cfg.seed)
        arr = self.candidates
        for r in range(rounds):
            if self._stop():
                return
            order = pick[:]
            rng.shuffle(order)
            cur = 0
            path: List[int] = []
            for ci in order:
                if len(path) >= self.cfg.max_k:
                    break
                v = arr[ci].scaled
                if not self.cfg.allow_negative and cur + v > self._target_s + self._tol_s:
                    continue
                # 以概率接受，或更接近目标则接受
                ns = cur + v
                if abs(ns - self._target_s) <= abs(cur - self._target_s) or rng.random() < 0.3:
                    path.append(ci)
                    cur = ns
                    if self._in_tol(cur) and len(path) >= self.cfg.min_k:
                        if self._add_solution(path[:], "random-greedy"):
                            return
                        break
            self._checked += 1


# ---------------------------------------------------------------------------
# 导出
# ---------------------------------------------------------------------------

def solutions_to_csv(solutions: Sequence[Solution], target: float) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["#", "序号组合", "数值组合", "项数", "合计", "目标", "差额", "策略"])
    for i, s in enumerate(solutions, 1):
        w.writerow(
            [
                i,
                " + ".join(s.seqs),
                " + ".join(f"{v:.2f}" for v in s.values),
                s.count,
                f"{s.total:.2f}",
                f"{target:.2f}",
                f"{s.diff:.2f}",
                s.strategy,
            ]
        )
    return buf.getvalue()


def export_solutions_csv(path: Path, solutions: Sequence[Solution], target: float) -> None:
    path.write_text(solutions_to_csv(solutions, target), encoding="utf-8-sig")
