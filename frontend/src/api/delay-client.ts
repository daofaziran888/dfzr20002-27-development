/** 施工延期 → 验收改约流转 API。 */
import { request } from './client'

const BASE = '/api/exhibition'

export interface ChecklistBrief {
  checklist_id: number
  item: string
  standard?: string
  关联节点: string
  status?: string
}

export interface RescheduledSlot {
  appointment_id: number
  appointment_no: string
  slot: string
  items: number[]
  batch: string
}

export interface AppointmentDetail {
  ok: boolean
  appointment: Record<string, unknown>
  appointment_status: string
  signin_status: string
  slot: string
  inspectors: string[]
  executable_items: ChecklistBrief[]
  reschedule_items: ChecklistBrief[]
  completed_items: ChecklistBrief[]
  rescheduled_to: RescheduledSlot[]
  can_check_in: boolean
  can_inspect_now: boolean
}

export interface RescheduleResult {
  ok: boolean
  idempotent: boolean
  reason: string
  affected_nodes: string[]
  receipts: Record<string, unknown>[]
  new_appointments: Record<string, unknown>[]
  appointment_summaries: Record<string, unknown>[]
  notice?: Record<string, unknown>
}

export interface DelayNoticeInput {
  通知编号: string
  延期节点: string
  所属展位: string
  原计划时间: string
  延期时长: string
  延期后时间: string
  提报班组?: string
  备注说明?: string
}

async function readJson<T>(response: Response): Promise<T> {
  const body = (await response.json()) as T & { detail?: string }
  if (!response.ok) throw new Error(body.detail ?? `接口返回 ${response.status}`)
  return body
}

/** 登记施工延期通知。 */
export async function createDelayNotice(input: DelayNoticeInput): Promise<{ ok: boolean; entry: Record<string, unknown> }> {
  const response = await request(`${BASE}/delay-notice`, {
    method: 'POST',
    body: JSON.stringify(input),
  })
  return readJson(response)
}

/** 提报延期并出具验收改约回执；同一通知重投为幂等请求。 */
export async function submitReschedule(noticeId: number): Promise<RescheduleResult> {
  const response = await request(`${BASE}/delay-notice/${noticeId}/reschedule`, { method: 'POST' })
  return readJson<RescheduleResult>(response)
}

/** 带班视角：原预约状态、可检部位、待改约部位与新时段。 */
export async function fetchAppointmentDetail(appointmentId: number): Promise<AppointmentDetail> {
  const response = await request(`${BASE}/appointment/${appointmentId}`)
  return readJson<AppointmentDetail>(response)
}

/** 带班使用原预约签到。 */
export async function signinAppointment(appointmentId: number): Promise<{ ok: boolean; message: string }> {
  const response = await request(`${BASE}/appointment/${appointmentId}/signin`, { method: 'POST' })
  return readJson(response)
}

/** 在原预约上完成一个保留检查部位的现场验收。 */
export async function completeAppointmentItem(
  appointmentId: number,
  checklistId: number,
): Promise<{ ok: boolean; reason: string }> {
  const response = await request(
    `${BASE}/appointment/${appointmentId}/items/${checklistId}/complete`,
    { method: 'POST' },
  )
  return readJson(response)
}

/** 通用资源列表（预约/通知/回执）。 */
export async function fetchResourceList(module: string): Promise<Record<string, unknown>[]> {
  const response = await request(`/api/${module}?size=100`)
  const body = (await response.json()) as { items: Record<string, unknown>[] }
  return body.items
}
