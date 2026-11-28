"""验收改约回执领域服务：由延期节点和原验收预约共同出具的改约凭证。

回执只读痕迹由 exhibition 引擎在改约时生成，不允许手工登记/编辑，
用于说明原预约中哪些检查部位保留、哪些转至新时段。
"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.store import store


class RescheduleReceiptService(BaseModuleService):
    MODULE = "reschedule_receipt"
    ENTITY = "验收改约回执"
    OPERATION_TERM = "出具回执"
    LIST_FIELDS = [
        "回执编号", "通知编号", "延期节点", "所属展位", "原预约编号", "新预约编号",
        "原检查时段", "新检查时段", "保留验收项", "转约验收项", "不受影响验收项",
        "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER = ["已出具", "已作废"]
    ACTION_RULES: dict[str, str] = {}
    NEGATIVE_ACTIONS: list[str] = []
    RELATED_MODULES = ["delay_notice", "acceptance_appointment", "checklist"]

    def create_entry(self, values):  # type: ignore[override]
        return None, ["验收改约回执只能由延期改约流程自动出具，不能手工登记"]

    def domain_snapshot(self) -> dict:
        base = super().domain_snapshot()
        base["receipt_count"] = len(store.rows(self.MODULE))
        return base
