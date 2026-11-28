"""施工延期 → 验收改约流转测试。

覆盖场景（对应业务需求）：
1. 地板铺装延期两小时，与已排定的组合验收冲突，延期节点+原预约出具改约回执；
2. 改约只影响延期节点及其 DAG 后继关联部位，无需等地板的独立部位保留在原预约；
3. 已完成的独立验收继续有效，不进入新预约；
4. 带班可凭原预约签到，查看原预约状态、还能做哪些检查、哪些要重新约；
5. 同一延期通知重投幂等，不会多创建一次预约（看不到两个新时段）；
6. 全部部位转走的原预约不再允许签到。
"""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services import exhibition, service_for
from app.store import store


# 受改约流程影响的表：每个用例前后做快照/还原，保证用例互不污染
TRACKED_TABLES = [
    "construction", "checklist", "acceptance_appointment",
    "delay_notice", "reschedule_receipt",
]


class DelayRescheduleTestCase(unittest.TestCase):
    def setUp(self):
        self._snapshot = {
            name: copy.deepcopy(store.rows(name)) for name in TRACKED_TABLES
        }
        self._id_counters = copy.deepcopy(store._id_counters)
        self._event_count = len(store.event_log.entries)

    def tearDown(self):
        for name in TRACKED_TABLES:
            store._tables[name] = copy.deepcopy(self._snapshot[name])
        store._id_counters = copy.deepcopy(self._id_counters)
        store.event_log.entries = store.event_log.entries[:self._event_count]
        store.rebuild_indices()

    def _create_floor_delay_notice(self) -> int:
        """登记「地板铺装延期两小时」通知，返回通知 id。"""
        service = service_for("delay_notice")
        entry, errors = service.create_entry({
            "通知编号": "DELAY-FLOOR-001",
            "延期节点": "地板铺装",
            "所属展位": "BOOT-A01",
            "原计划时间": "2026-09-19 09:00",
            "延期时长": "2小时",
            "延期后时间": "2026-09-19 11:00",
            "提报班组": "饰面安装组",
            "备注说明": "地板材料晚到两小时",
        })
        self.assertEqual(errors, [])
        return int(entry["id"])

    def test_delay_duration_and_slot_shift(self):
        """延期时长解析与时段平移：09:00-12:00 延后两小时应为 11:00-14:00。"""
        self.assertEqual(exhibition.parse_delay_minutes("2小时"), 120)
        self.assertEqual(exhibition.parse_delay_minutes("30分钟"), 30)
        shifted = exhibition.shift_inspection_slot("2026-09-19 09:00-12:00", 120)
        self.assertEqual(shifted, "2026-09-19 11:00-14:00")

    def test_successor_nodes_includes_transitive(self):
        """后继节点计算应含传递后继：强弱电布线 → 饰面安装 → 灯光影音联调/地板铺装。"""
        successors = exhibition.successor_nodes("强弱电布线")
        self.assertIn("饰面安装", successors)
        self.assertIn("灯光影音联调", successors)
        self.assertIn("地板铺装", successors)
        self.assertIn("安全复查", successors)

    def test_reschedule_splits_combined_appointment(self):
        """地板延期后组合预约被拆分：地板项转新时段，消防独立项保留，已完成项不受影响。"""
        notice_id = self._create_floor_delay_notice()
        result = exhibition.submit_delay_notice(notice_id)

        self.assertTrue(result["ok"], result.get("reason"))
        self.assertFalse(result["idempotent"])
        # 影响节点 = 地板铺装本身（种子 DAG 中地板无后继）
        self.assertEqual(result["affected_nodes"], ["地板铺装"])

        # 出具一张回执，生成一个新预约
        self.assertEqual(len(result["receipts"]), 1)
        self.assertEqual(len(result["new_appointments"]), 1)
        receipt = result["receipts"][0]
        new_appt = result["new_appointments"][0]

        # 新时段 = 原 09:00-12:00 顺延两小时
        self.assertEqual(receipt["原检查时段"], "2026-09-19 09:00-12:00")
        self.assertEqual(receipt["新检查时段"], "2026-09-19 11:00-14:00")
        self.assertEqual(new_appt["现场检查时段"], "2026-09-19 11:00-14:00")

        moved_ids = [b["checklist_id"] for b in receipt["转约验收项"]]
        retained_ids = [b["checklist_id"] for b in receipt["保留验收项"]]
        unaffected_ids = [b["checklist_id"] for b in receipt["不受影响验收项"]]
        # 地板平整度(7) 以前置完工为前提 → 转约
        self.assertEqual(moved_ids, [7])
        # 消防通道(4)、消防设施(8) 无需等地板 → 保留在原预约
        self.assertEqual(sorted(retained_ids), [4, 8])
        # 配电标识(9) 已完成的独立验收 → 不受影响、继续有效
        self.assertEqual(unaffected_ids, [9])
        self.assertEqual(store.find("checklist", 9)["status"], "已确认")

        # 新预约只承接转约部位
        self.assertEqual(new_appt["验收项清单"], [7])
        self.assertEqual(new_appt["来源预约"], 1)
        self.assertEqual(new_appt["改约批次"], "DELAY-FLOOR-001")

        # 原预约变为部分改约，保留消防两项
        original = store.find("acceptance_appointment", 1)
        self.assertEqual(original["status"], "部分改约")
        self.assertEqual(sorted(original["保留验收项"]), [4, 8])
        self.assertEqual(original["转约验收项"], [7])

    def test_foreman_signin_and_detail_view(self):
        """带班用原预约签到，可查看原预约状态、可检部位与待改约部位。"""
        notice_id = self._create_floor_delay_notice()
        exhibition.submit_delay_notice(notice_id)

        detail = exhibition.appointment_detail(1)
        self.assertTrue(detail["ok"])
        self.assertEqual(detail["appointment_status"], "部分改约")
        self.assertEqual(detail["signin_status"], "未签到")
        self.assertTrue(detail["can_check_in"])
        # 还能做：消防通道、消防设施
        self.assertEqual(
            sorted(item["checklist_id"] for item in detail["executable_items"]), [4, 8])
        # 要重新约：地板平整度
        self.assertEqual(
            [item["checklist_id"] for item in detail["reschedule_items"]], [7])
        # 已完成仍有效：配电标识
        self.assertEqual(
            [item["checklist_id"] for item in detail["completed_items"]], [9])
        # 新时段指向 11:00-14:00 的改约预约
        self.assertEqual(len(detail["rescheduled_to"]), 1)
        self.assertEqual(detail["rescheduled_to"][0]["slot"], "2026-09-19 11:00-14:00")

        # 带班使用原预约签到（检查员已出发，原预约仍可签到）
        service = service_for("acceptance_appointment")
        entry, message = service.run_action(1, "带班签到")
        self.assertIsNotNone(entry, message)
        self.assertEqual(entry["签到状态"], "已签到")

        # 重复签到被拦截
        entry2, message2 = service.run_action(1, "带班签到")
        self.assertIsNotNone(entry2)
        self.assertIn("已签到", message2)

        # 保留部位可在原预约现场签收
        done = exhibition.complete_appointment_item(1, 4)
        self.assertTrue(done["ok"])
        self.assertEqual(store.find("checklist", 4)["status"], "已确认")
        # 转约部位不能在原预约签收
        blocked = exhibition.complete_appointment_item(1, 7)
        self.assertFalse(blocked["ok"])

    def test_resubmit_same_notice_is_idempotent(self):
        """同一延期通知重投不重复创建预约：两次提交后只有一个新时段。"""
        notice_id = self._create_floor_delay_notice()
        first = exhibition.submit_delay_notice(notice_id)
        self.assertFalse(first["idempotent"])
        first_new_ids = [a["id"] for a in first["new_appointments"]]

        second = exhibition.submit_delay_notice(notice_id)
        self.assertTrue(second["idempotent"])
        second_new_ids = [a["id"] for a in second["new_appointments"]]
        self.assertEqual(first_new_ids, second_new_ids)

        # 全库仍只有原预约 + 一个改约预约，带班不会看到两个新时段
        appointments = store.rows("acceptance_appointment")
        self.assertEqual(len(appointments), 2)
        new_slots = [
            a["现场检查时段"] for a in appointments
            if a.get("改约批次") == "DELAY-FLOOR-001"
        ]
        self.assertEqual(new_slots, ["2026-09-19 11:00-14:00"])
        # 回执也只有一张
        self.assertEqual(len(store.rows("reschedule_receipt")), 1)

    def test_duplicate_notice_number_rejected_at_registration(self):
        """服务层直接拒绝相同通知编号的再次登记。"""
        self._create_floor_delay_notice()
        service = service_for("delay_notice")
        _, errors = service.create_entry({
            "通知编号": "DELAY-FLOOR-001",
            "延期节点": "地板铺装",
            "所属展位": "BOOT-A01",
            "原计划时间": "2026-09-19 09:00",
            "延期时长": "2小时",
            "延期后时间": "2026-09-19 11:00",
        })
        self.assertTrue(any("已存在" in e for e in errors))

    def test_reschedule_reaches_dag_successor_items(self):
        """改约影响后继节点：关联到地板后继节点的验收项也要转新时段。"""
        # 构造地板的后继节点和关联验收项
        construction_rows = store.rows("construction")
        construction_rows.append({
            "id": store.next_id("construction"), "status": "待确认", "pending": True,
            "abnormal": False, "节点名称": "地毯收边", "计划日期": "2026-09-19",
            "完成日期": "", "前置节点": "地板铺装", "登记编号": "CONS-T1",
            "负责人": "刘施工", "生效版本": "v1.0", "备注说明": "BOOT-A01 测试后继",
        })
        checklist_rows = store.rows("checklist")
        carpet_item = {
            "id": store.next_id("checklist"), "status": "待确认", "pending": True,
            "abnormal": False, "验收条目": "地毯收边收口验收", "验收标准": "收口顺直无翘边",
            "负责班组": "BOOT-A01", "关联节点": "地毯收边", "完成时间": "2026-09-19",
            "登记编号": "CHEC-T1", "负责人": "郑安全", "生效版本": "v1.0", "备注说明": "后继节点验收项",
        }
        checklist_rows.append(carpet_item)
        # 挂到组合预约上
        store.find("acceptance_appointment", 1)["验收项清单"].append(carpet_item["id"])

        notice_id = self._create_floor_delay_notice()
        result = exhibition.submit_delay_notice(notice_id)
        self.assertTrue(result["ok"], result.get("reason"))

        self.assertIn("地毯收边", result["affected_nodes"])
        moved_ids = [
            b["checklist_id"] for b in result["receipts"][0]["转约验收项"]
        ]
        self.assertIn(carpet_item["id"], moved_ids)
        self.assertIn(7, moved_ids)

    def test_fully_rescheduled_appointment_cannot_signin(self):
        """全部部位转走的预约状态为已全部改约，带班签到被拒绝。"""
        # 让原预约只剩地板项（消防两项先签收完成）
        for cid in (4, 8):
            item = store.find("checklist", cid)
            item["status"] = "已确认"
            item["pending"] = False

        notice_id = self._create_floor_delay_notice()
        result = exhibition.submit_delay_notice(notice_id)
        self.assertTrue(result["ok"])
        original = store.find("acceptance_appointment", 1)
        self.assertEqual(original["status"], "已全部改约")

        detail = exhibition.appointment_detail(1)
        self.assertFalse(detail["can_check_in"])
        self.assertFalse(detail["can_inspect_now"])

        service = service_for("acceptance_appointment")
        entry, message = service.run_action(1, "带班签到")
        self.assertIsNone(entry)
        self.assertIn("全部转至新时段", message)

    def test_receipt_cannot_be_created_manually(self):
        """改约回执只能由流程自动出具，手工登记被拒绝。"""
        service = service_for("reschedule_receipt")
        entry, errors = service.create_entry({"回执编号": "RECP-X"})
        self.assertIsNone(entry)
        self.assertTrue(errors)

    def test_independent_appointment_not_affected_by_other_booth_delay(self):
        """其他展位的延期不影响 BOOT-A01 的预约。"""
        service = service_for("delay_notice")
        entry, errors = service.create_entry({
            "通知编号": "DELAY-OTHER-001",
            "延期节点": "地板铺装",
            "所属展位": "BOOT-B99",
            "原计划时间": "2026-09-19 09:00",
            "延期时长": "1小时",
            "延期后时间": "2026-09-19 10:00",
        })
        self.assertEqual(errors, [])
        result = exhibition.submit_delay_notice(int(entry["id"]))
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["new_appointments"]), 0)
        self.assertEqual(store.find("acceptance_appointment", 1)["status"], "已排定")


if __name__ == "__main__":
    unittest.main(verbosity=2)
