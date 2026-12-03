"""活动日志：记录每一次数据变更与 AI 工具调用。

对应 Twenty CRM 的 timeline / activity 能力：谁在什么时候对哪条记录做了什么，
可追溯、可审计。这里用内存列表 + 可选 JSONL 持久化实现。
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class Activity:
    """一条活动记录。"""

    seq: int
    ts: float
    action: str
    object_name: str
    record_id: str
    detail: str = ""

    def format(self) -> str:
        """人类可读的一行摘要。"""
        return (
            f"#{self.seq:02d} [{self.action}] {self.object_name}/"
            f"{self.record_id} - {self.detail}"
        )


class ActivityLog:
    """活动日志容器：支持顺序追加、按记录过滤与统计。"""

    def __init__(self, path: str | Path | None = None):
        self.records: list[Activity] = []
        self.path = Path(path) if path else None
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def record(
        self, action: str, object_name: str, record_id: str, detail: str = ""
    ) -> Activity:
        """追加一条活动，可选写入 JSONL 文件。"""
        entry = Activity(
            seq=len(self.records) + 1,
            ts=time.time(),
            action=action,
            object_name=object_name,
            record_id=record_id,
            detail=detail,
        )
        self.records.append(entry)
        if self.path:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(asdict(entry), ensure_ascii=False) + "\n")
        return entry

    def for_record(self, record_id: str) -> list[Activity]:
        """查询某条记录的全部活动。"""
        return [a for a in self.records if a.record_id == record_id]

    def timeline(self) -> list[str]:
        """返回全部活动的格式化摘要。"""
        return [a.format() for a in self.records]

    def counts(self) -> dict[str, int]:
        """按动作类型统计活动次数。"""
        result: dict[str, int] = {}
        for a in self.records:
            result[a.action] = result.get(a.action, 0) + 1
        return result
