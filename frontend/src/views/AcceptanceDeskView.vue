<template>
  <section class="page">
    <header class="page-head">
      <div>
        <h2>验收预约台</h2>
        <p class="page-desc">
          施工延期后按延期节点和原验收预约出具改约回执：独立检查部位保留在原预约，
          以前置完工为前提的部位重新发放现场检查时段，同一延期通知重投不会多创建预约。
        </p>
      </div>
    </header>

    <p v-if="message" class="error-text" :class="{ 'text-success': okFlag }">{{ message }}</p>

    <!-- 第一步：提报延期 -->
    <section class="info-card">
      <h4>① 提报施工延期通知</h4>
      <form class="delay-form" @submit.prevent="submitNotice">
        <label class="filter-item">
          <span>通知编号</span>
          <input v-model="form.通知编号" data-testid="notice-no" required />
        </label>
        <label class="filter-item">
          <span>延期节点</span>
          <input v-model="form.延期节点" data-testid="delay-node" required />
        </label>
        <label class="filter-item">
          <span>所属展位</span>
          <input v-model="form.所属展位" required />
        </label>
        <label class="filter-item">
          <span>延期时长</span>
          <input v-model="form.延期时长" data-testid="delay-duration" required />
        </label>
        <label class="filter-item wide">
          <span>延期后时间</span>
          <input v-model="form.延期后时间" required />
        </label>
        <button class="btn primary" data-testid="submit-delay" type="submit" :disabled="busy">
          {{ busy ? '处理中…' : '登记并出具改约回执' }}
        </button>
      </form>
      <p class="hint">演示场景：地板铺装延期两小时，与 09:00-12:00 的组合验收冲突，消防检查员已出发。</p>
    </section>

    <!-- 第二步：改约回执 -->
    <section v-if="lastResult" class="info-card">
      <h4>
        ② 改约回执
        <span class="badge" :class="lastResult.idempotent ? 'badge-idem' : 'badge-new'">
          {{ lastResult.idempotent ? '幂等重投：未新建预约' : '首次提报：已出具回执' }}
        </span>
      </h4>
      <p>受影响节点（延期节点及其 DAG 后继）：{{ lastResult.affected_nodes.join('、') || '—' }}</p>
      <table class="data-table inner">
        <thead>
          <tr>
            <th>回执编号</th><th>原预约</th><th>原时段</th><th>新时段</th>
            <th>转约部位</th><th>原预约保留</th><th>不受影响（已完成）</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="receipt in lastResult.receipts" :key="String(receipt.id)">
            <td>{{ receipt.回执编号 }}</td>
            <td>{{ receipt.原预约编号 }}</td>
            <td>{{ receipt.原检查时段 }}</td>
            <td class="text-danger">{{ receipt.新检查时段 }}</td>
            <td>{{ names(receipt.转约验收项) }}</td>
            <td class="text-success">{{ names(receipt.保留验收项) }}</td>
            <td>{{ names(receipt.不受影响验收项) }}</td>
          </tr>
          <tr v-if="!lastResult.receipts.length">
            <td colspan="7" class="empty-state">该通知已处理过，重投未再生成回执（幂等）</td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- 第三步：带班视图 -->
    <section class="info-card">
      <h4>③ 带班视图（原预约 APPT-0001）</h4>
      <div class="foreman-actions">
        <button class="btn" data-testid="refresh-detail" type="button" @click="loadDetail">刷新原预约</button>
        <button
          class="btn primary"
          data-testid="signin"
          type="button"
          :disabled="!detail?.can_check_in"
          @click="signin"
        >
          使用原预约签到
        </button>
      </div>

      <div v-if="detail" class="detail-grid">
        <p>
          原预约状态：<strong>{{ detail.appointment_status }}</strong>
          ｜签到状态：<strong>{{ detail.signin_status }}</strong>
          ｜时段：{{ detail.slot }}
        </p>
        <p>检查人员：{{ detail.inspectors.join('、') }}</p>

        <div class="item-col">
          <h5 class="text-success">现在还能检查（无需等地板）</h5>
          <ul>
            <li v-for="item in detail.executable_items" :key="item.checklist_id">
              {{ item.item }}
              <button class="link" type="button" @click="completeItem(item.checklist_id)">现场签收</button>
            </li>
          </ul>
          <p v-if="!detail.executable_items.length" class="empty-state">无保留部位</p>
        </div>

        <div class="item-col">
          <h5 class="text-danger">要重新约（以前置完工为前提）</h5>
          <ul>
            <li v-for="item in detail.reschedule_items" :key="item.checklist_id">
              {{ item.item }}（关联节点：{{ item.关联节点 || '—' }}）
            </li>
          </ul>
          <p v-if="!detail.reschedule_items.length" class="empty-state">无待改约部位</p>
        </div>

        <div class="item-col">
          <h5>已完成的独立验收（继续有效）</h5>
          <ul>
            <li v-for="item in detail.completed_items" :key="item.checklist_id">{{ item.item }}</li>
          </ul>
        </div>

        <div class="item-col">
          <h5>改约后新发放的检查时段</h5>
          <ul>
            <li v-for="slot in detail.rescheduled_to" :key="slot.appointment_id">
              {{ slot.appointment_no }} ｜ {{ slot.slot }}
            </li>
          </ul>
          <p v-if="!detail.rescheduled_to.length" class="empty-state">暂无改约时段</p>
        </div>
      </div>
    </section>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  completeAppointmentItem,
  createDelayNotice,
  fetchAppointmentDetail,
  signinAppointment,
  submitReschedule,
} from '@/api/delay-client'
import type { AppointmentDetail, RescheduleResult } from '@/api/delay-client'

const ORIGINAL_APPOINTMENT_ID = 1

const form = ref({
  通知编号: 'DELAY-FLOOR-001',
  延期节点: '地板铺装',
  所属展位: 'BOOT-A01',
  原计划时间: '2026-09-19 09:00',
  延期时长: '2小时',
  延期后时间: '2026-09-19 11:00',
  提报班组: '饰面安装组',
  备注说明: '地板材料晚到两小时',
})

const busy = ref(false)
const message = ref('')
const okFlag = ref(false)
const lastResult = ref<RescheduleResult | null>(null)
const detail = ref<AppointmentDetail | null>(null)

function names(briefs: unknown): string {
  const list = Array.isArray(briefs) ? (briefs as { item: string }[]) : []
  return list.map((b) => b.item).join('、') || '—'
}

function flash(text: string, ok = false) {
  message.value = text
  okFlag.value = ok
}

async function submitNotice() {
  busy.value = true
  message.value = ''
  try {
    const created = await createDelayNotice({ ...form.value })
    const result = await submitReschedule(Number(created.entry.id))
    lastResult.value = result
    flash(result.reason, true)
    await loadDetail()
  } catch (error) {
    // 通知已存在时，直接提示并刷新带班视图（后端保证同编号不会重复改约）
    flash(error instanceof Error ? error.message : '延期提报失败', false)
    await loadDetail()
  } finally {
    busy.value = false
  }
}

async function loadDetail() {
  try {
    detail.value = await fetchAppointmentDetail(ORIGINAL_APPOINTMENT_ID)
  } catch (error) {
    flash(error instanceof Error ? error.message : '原预约读取失败', false)
  }
}

async function signin() {
  try {
    const result = await signinAppointment(ORIGINAL_APPOINTMENT_ID)
    flash(result.message, true)
    await loadDetail()
  } catch (error) {
    flash(error instanceof Error ? error.message : '签到失败', false)
  }
}

async function completeItem(checklistId: number) {
  try {
    const result = await completeAppointmentItem(ORIGINAL_APPOINTMENT_ID, checklistId)
    flash(result.reason, result.ok)
    await loadDetail()
  } catch (error) {
    flash(error instanceof Error ? error.message : '现场签收失败', false)
  }
}

onMounted(loadDetail)
</script>

<style scoped>
.delay-form {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: flex-end;
}
.delay-form .wide { flex: 1 1 240px; }
.hint { color: #999; font-size: 12px; margin-top: 8px; }
.badge {
  display: inline-block;
  margin-left: 8px;
  padding: 2px 10px;
  border-radius: 10px;
  font-size: 12px;
  font-weight: normal;
}
.badge-new { background: #e6f7ff; color: #1890ff; }
.badge-idem { background: #fff7e6; color: #fa8c16; }
.data-table.inner { margin-top: 8px; }
.foreman-actions { display: flex; gap: 12px; margin-bottom: 12px; }
.detail-grid { display: flex; flex-direction: column; gap: 8px; }
.item-col {
  background: #fff;
  border-radius: 6px;
  padding: 10px 14px;
  border: 1px solid #f0f0f0;
}
.item-col h5 { margin: 0 0 6px; }
.item-col ul { margin: 0; padding-left: 18px; }
.text-success { color: #52c41a; }
.text-danger { color: #f5222d; }
</style>
