# -*- coding: utf-8 -*-
"""
独立进程中的求解任务。
与 UI 进程分离，真正占用多核且不共享 GIL，界面不会被算力卡死。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple


def run_solve_job(
    payload: Dict[str, Any],
    progress_queue,
    result_queue,
    cancel_event,
) -> None:
    """
    子进程入口。payload:
      - text: 编辑框原文（优先解析）
      - items: 可选 [(seq, value, index), ...]
      - config: SolveConfig 字段 dict
    """
    try:
        # 子进程内导入，避免 Windows spawn 时重复初始化 UI
        from solver import (
            MAX_SAFE_ITEMS,
            Item,
            SolveConfig,
            SolveProgress,
            SubsetSumSolver,
            parse_combo_document,
        )

        def put_progress(
            stage: str,
            percent: float,
            message: str = "",
            found: int = 0,
            checked: int = 0,
        ) -> None:
            try:
                progress_queue.put_nowait(
                    {
                        "type": "progress",
                        "stage": stage,
                        "percent": float(percent),
                        "message": (message or "")[:100],
                        "found": int(found),
                        "checked": int(checked),
                    }
                )
            except Exception:
                pass

        put_progress("准备", 1, "子进程启动…")

        cfg_dict = dict(payload.get("config") or {})
        cfg = SolveConfig(**cfg_dict)

        items: List[Item] = []
        text = payload.get("text")
        raw_items = payload.get("items")

        if raw_items is not None:
            put_progress("准备", 4, f"载入 {len(raw_items)} 条…")
            items = [
                Item(seq=str(s), value=float(v), index=int(i))
                for s, v, i in raw_items
            ]
        elif text:
            put_progress("解析数据", 5, "解析编辑框…")
            doc = parse_combo_document(text)
            items = list(doc.items)
        else:
            result_queue.put(
                {"type": "done", "ok": False, "error": "没有可求解的数据。"}
            )
            return

        if len(items) > MAX_SAFE_ITEMS:
            items = items[:MAX_SAFE_ITEMS]
            put_progress("解析数据", 8, f"已截断至 {MAX_SAFE_ITEMS} 条")

        if not items:
            result_queue.put(
                {
                    "type": "done",
                    "ok": False,
                    "error": "没有有效「序号 + 数值」数据。",
                }
            )
            return

        put_progress("求解中", 10, f"{len(items)} 条数据，独立进程计算…")

        def on_progress(p: SolveProgress) -> None:
            put_progress(
                p.stage or "求解中",
                p.percent,
                p.message,
                found=p.found,
                checked=p.checked,
            )

        def should_cancel() -> bool:
            try:
                return bool(cancel_event.is_set())
            except Exception:
                return False

        # yield_sleep=0：独立进程不需要为 UI 让 GIL，只上报进度
        solver = SubsetSumSolver(
            items,
            cfg,
            on_progress=on_progress,
            should_cancel=should_cancel,
            yield_sleep=0.0,
        )
        result = solver.solve()

        # 结果用简单结构回传，避免部分环境 pickle 问题
        sols = []
        for s in result.solutions:
            sols.append(
                {
                    "indices": list(s.indices),
                    "seqs": list(s.seqs),
                    "values": list(s.values),
                    "total": s.total,
                    "diff": s.diff,
                    "strategy": s.strategy,
                }
            )
        result_queue.put(
            {
                "type": "done",
                "ok": True,
                "result": {
                    "solutions": sols,
                    "elapsed_sec": result.elapsed_sec,
                    "strategies_used": list(result.strategies_used),
                    "candidates": result.candidates,
                    "filtered_out": result.filtered_out,
                    "stopped_reason": result.stopped_reason,
                    "notes": list(result.notes),
                    "item_count": len(items),
                },
            }
        )
    except MemoryError:
        try:
            result_queue.put(
                {
                    "type": "done",
                    "ok": False,
                    "error": "内存不足。请减少数据量或降低最大项数/最多解数。",
                }
            )
        except Exception:
            pass
    except Exception as e:
        import traceback

        try:
            result_queue.put(
                {
                    "type": "done",
                    "ok": False,
                    "error": f"{e}\n{traceback.format_exc()}",
                }
            )
        except Exception:
            pass
