"""验收预约领域服务：组合验收预约的登记、带班签到与改约状态管理。

真正的延期改约拆分逻辑在 app.services.exhibition 引擎中，
本服务只承载预约自身的状态流转和带班签到。
"""
from __future__ import annotations

import copy
import time
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class AcceptanceAppointmentService(BaseModuleService):
    MODULE = "acceptance_appointment"
    ENTITY = "验收预约"
    OPERATION_TERM = "带班签到"
    LIST_FIELDS = [
        "预约编号", "所属展位", "现场检查时段", "验收项清单", "检查人员", "带班",
        "关联节点", "来源预约", "改约批次", "签到状态", "保留验收项", "转约验收项",
        "完成验收项", "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["预约编号", "所属展位", "现场检查时段", "验收项清单"]
    STATUS_ORDER = ["已排定", "部分改约", "已全部改约", "已完成", "已取消"]
    ACTION_RULES = {"取消预约": "已取消"}
    NEGATIVE_ACTIONS = ["取消预约"]
    RELATED_MODULES = ["checklist", "construction", "delay_notice"]

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, errors = super().create_entry(values)
        if entry is not None:
            # 通用登记骨架写入的是业务字段，补齐预约运行态字段
            entry.setdefault("验收项清单", [])
            entry.setdefault("检查人员", [])
            entry.setdefault("关联节点", "")
            entry["来源预约"] = None
            entry["改约批次"] = ""
            entry["签到状态"] = "未签到"
            entry["签到时间"] = ""
            entry["保留验收项"] = []
            entry["转约验收项"] = []
            entry["完成验收项"] = []
            entry["status"] = "已排定"
            entry["pending"] = True
        return entry, errors

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if action != "带班签到":
            return super().run_action(entry_id, action)

        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") == "已全部改约":
            return None, "该预约的检查部位已全部转至新时段，不能再签到"
        if entry.get("签到状态") == "已签到":
            return entry, "该预约已签到，请勿重复签到"

        before_state = copy.deepcopy(entry)
        entry["签到状态"] = "已签到"
        entry["签到时间"] = time.strftime("%Y-%m-%d %H:%M", time.localtime())
        store.event_log.record(
            module=self.MODULE,
            entry_id=entry_id,
            action="带班签到",
            before=before_state,
            after=copy.deepcopy(entry),
            extra={"booth_no": entry.get("所属展位", ""), "appointment_no": entry.get("预约编号", "")},
        )
        store.rebuild_indices()
        return entry, f"验收预约 {entry.get('预约编号', '')} 已签到"

    def domain_snapshot(self) -> dict[str, Any]:
        base = super().domain_snapshot()
        rows = store.rows(self.MODULE)
        base["signed_count"] = sum(1 for r in rows if r.get("签到状态") == "已签到")
        base["rescheduled_count"] = sum(
            1 for r in rows if r.get("status") in ("部分改约", "已全部改约"))
        return base
