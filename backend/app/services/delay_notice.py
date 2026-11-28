"""施工延期通知领域服务：施工方提报进度节点延期，驱动验收改约流转。

通知本身只有登记/撤回；真正的预约拆分与回执出具由 exhibition 引擎完成，
同一通知编号重投不会重复创建预约（幂等键：通知编号）。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class DelayNoticeService(BaseModuleService):
    MODULE = "delay_notice"
    ENTITY = "延期通知"
    OPERATION_TERM = "提报延期"
    LIST_FIELDS = [
        "通知编号", "延期节点", "所属展位", "原计划时间", "延期时长", "延期后时间",
        "提报班组", "通知来源", "处理状态", "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["通知编号", "延期节点", "所属展位", "原计划时间", "延期时长", "延期后时间"]
    STATUS_ORDER = ["待处理", "已改约", "已撤回"]
    ACTION_RULES = {"撤回通知": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回通知"]
    RELATED_MODULES = ["construction", "acceptance_appointment", "reschedule_receipt"]

    def validate_entry(self, values: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        notice_no = str(values.get("通知编号", "")).strip()
        if notice_no and any(
            str(row.get("通知编号", "")) == notice_no
            for row in store.rows(self.MODULE)
        ):
            errors.append(f"延期通知编号 {notice_no} 已存在，重复提报不能再次创建改约")
        node_name = str(values.get("延期节点", "")).strip()
        if node_name and not any(
            str(row.get("节点名称", "")) == node_name
            for row in store.rows("construction")
        ):
            errors.append(f"延期节点「{node_name}」在搭建进度中不存在")
        return errors

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, errors = super().create_entry(values)
        if entry is not None:
            entry.setdefault("提报班组", "")
            entry.setdefault("通知来源", "施工方现场提报")
            entry["处理状态"] = "待处理"
            entry["status"] = "待处理"
            entry["pending"] = True
        return entry, errors

    def domain_snapshot(self) -> dict[str, Any]:
        base = super().domain_snapshot()
        rows = store.rows(self.MODULE)
        base["processed_count"] = sum(1 for r in rows if r.get("处理状态") == "已改约")
        return base
