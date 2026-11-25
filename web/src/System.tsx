import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import { api, path, read, type Model } from "./api/client"
import { can, useSecure, useSession } from "./auth"
import { date, digits, integer, num, string } from "./format"
import { EditButton, Listing } from "./Lists"
import { StateFilter } from "./Operations"
import { Button, Check, Details, Dialog, ErrorNote, Field, Form, Input, Loading, PageHeader, Section, Select, Status, Table, Textarea, usePagination } from "./ui"

const settingsLabels: Record<string, string> = {
  receipt_retention_days: "مدت نگهداری تصویر رسید به روز",
  backup_retention_days: "مدت نگهداری بکاپ به روز",
  receipt_review_mode: "روش بررسی رسید", receipt_risk_policy: "سیاست ریسک رسید",
  maintenance_mode: "حالت تعمیرات", force_join_channels: "کانال‌های عضویت اجباری",
  default_language: "زبان پیش‌فرض", currency_display: "واحد نمایش مبلغ",
  payment_window_minutes: "مهلت پرداخت به دقیقه", bot_feature_flags: "قابلیت‌های فعال ربات",
  unique_amount_min_rials: "حداقل اختلاف مبلغ اختصاصی", unique_amount_max_rials: "حداکثر اختلاف مبلغ اختصاصی",
  wallet_topup_amounts_rial: "مبالغ پیشنهادی شارژ کیف پول", trial_plan_id: "شناسهٔ پلن آزمایشی",
  trial_cooldown_hours: "فاصلهٔ مجاز دریافت اشتراک آزمایشی", expiry_warning_days: "مهلت هشدار انقضا",
  traffic_warning_percent: "آستانهٔ هشدار مصرف حجم", bot_alert_chat_ids: "شناسهٔ چت‌های دریافت هشدار",
  telegram_admin_topics: "تاپیک‌های گزارش تلگرام",
  referral_program: "برنامهٔ معرفی دوستان", join_campaigns: "کمپین‌های عضویت اجباری",
  welcome_discount: "کد خودکار اولین خرید",
}
const topicSetting = "telegram_admin_topics"
const topicLabels = {
  receipts: "رسیدها",
  sales: "خرید و تمدید",
  errors: "خطاها و سلامت پنل",
  daily: "خلاصهٔ روزانه",
}
type Topic = keyof typeof topicLabels
type Destination = { chat_id: number; thread_id: number }
type Routes = Partial<Record<Topic, Destination | null>>
const topicNames = Object.keys(topicLabels) as Topic[]

function readRoutes(data: FormData): Routes {
  const routes: Routes = {}
  for (const topic of topicNames) {
    const chat = digits(string(data, `${topic}_chat`))
    const thread = digits(string(data, `${topic}_thread`))
    if (!chat && !thread) {
      routes[topic] = null
      continue
    }
    const chatId = Number(chat)
    const threadId = Number(thread)
    if (!/^-\d+$/.test(chat) || !Number.isSafeInteger(chatId) || chatId >= 0 ||
        !/^\d+$/.test(thread) || !Number.isSafeInteger(threadId) || threadId <= 0) {
      throw new Error(`برای «${topicLabels[topic]}» شناسهٔ گروه و تاپیک را وارد کنید.`)
    }
    routes[topic] = { chat_id: chatId, thread_id: threadId }
  }
  return routes
}

function TopicFields({ routes }: { routes: Routes }) {
  return <>
    <p>ربات باید اجازهٔ ارسال پیام در گروه را داشته باشد. برای غیرفعال کردن هر گزارش، هر دو شناسه را خالی بگذارید.</p>
    {topicNames.map(topic => <fieldset key={topic} className="topic-route">
      <legend>{topicLabels[topic]}</legend>
      <div className="field-grid">
        <Field label="شناسهٔ گروه"><Input name={`${topic}_chat`} dir="ltr" defaultValue={routes[topic]?.chat_id} placeholder="-100…" /></Field>
        <Field label="شناسهٔ تاپیک"><Input name={`${topic}_thread`} dir="ltr" inputMode="numeric" defaultValue={routes[topic]?.thread_id} /></Field>
      </div>
    </fieldset>)}
  </>
}
const settingChoices: Record<string, Record<string, string>> = {
  receipt_review_mode: { manual: "دستی", assisted: "با کمک OCR", auto_approve: "تأیید خودکار طبق سیاست ریسک" },
  default_language: { fa: "فارسی", en: "انگلیسی" },
  currency_display: { rial: "ریال", toman: "تومان" },
}
function display(value: unknown) {
  if (typeof value === "boolean") return value ? "فعال" : "غیرفعال"
  if (typeof value === "number") return num(value)
  if (typeof value === "string") return value
  return JSON.stringify(value) ?? "—"
}

export function Settings() {
  const [setting, select] = useState<Model<"SettingOut">>()
  const cache = useQueryClient()
  const secure = useSecure()
  const write = can(useSession(), "settings.write")
  const query = useQuery({ queryKey: ["settings"], queryFn: () => read(api.GET(path("/settings"))) })
  const choices = setting && settingChoices[setting.key]
  return <>
    <PageHeader title="تنظیمات ربات" description="مقادیر عملیاتی ربات، بررسی رسید و محدودیت‌ها" />
    <Section>
      <ErrorNote error={query.error} />{query.isPending && <Loading />}
      {query.data && <Table rows={query.data.map(row => ({ ...row, id: row.key }))} columns={[
        { title: "تنظیم", render: row => <><strong>{settingsLabels[row.key] ?? row.key}</strong>{settingsLabels[row.key] && <small className="setting-key" dir="ltr">{row.key}</small>}</> },
        { title: "مقدار", render: row => row.key === topicSetting
          ? topicNames.filter(topic => (row.value as Routes)?.[topic]).map(topic => topicLabels[topic]).join("، ") || "تنظیم نشده"
          : <bdi>{settingChoices[row.key]?.[String(row.value)] ?? display(row.value)}</bdi> },
        ...(write ? [{ title: "عملیات", render: (row: Model<"SettingOut">) => <EditButton onClick={() => select(row)}>ویرایش</EditButton> }] : []),
      ]} />}
    </Section>
    {setting && <Dialog title={settingsLabels[setting.key] ?? setting.key} onClose={() => select(undefined)}>
      <Form cancel={() => select(undefined)} onSave={async data => {
        let value: unknown
        if (setting.key === topicSetting) value = readRoutes(data)
        else if (typeof setting.value === "boolean") value = data.has("value")
        else if (typeof setting.value === "number") value = integer(data.get("value"))
        else if (setting.type === "string") value = string(data, "value")
        else {
          try { value = JSON.parse(string(data, "value")) as unknown } catch { throw new Error("مقدار را در قالب JSON معتبر وارد کنید.") }
        }
        await secure(() => read(api.PUT(path("/settings/{key}"), { params: { path: { key: setting.key } }, body: { value } })))
        await cache.invalidateQueries({ queryKey: ["settings"] })
        select(undefined)
      }}>
        {setting.key === topicSetting ? <TopicFields routes={(setting.value ?? {}) as Routes} /> :
          typeof setting.value === "boolean" ? <Check name="value" defaultChecked={setting.value}>فعال</Check> :
          choices ? <Field label="مقدار"><Select name="value" defaultValue={String(setting.value)}>
            {Object.entries(choices).map(([value, title]) => <option value={value} key={value}>{title}</option>)}
          </Select></Field> :
          typeof setting.value === "number" || setting.type === "string"
            ? <Field label="مقدار"><Input name="value" dir="ltr" defaultValue={String(setting.value)} /></Field>
            : <Field label="مقدار (JSON)"><Textarea name="value" dir="ltr" defaultValue={JSON.stringify(setting.value, null, 2)} required /></Field>}
      </Form>
    </Dialog>}
  </>
}

export function Jobs() {
  const { offset, limit, setOffset } = usePagination()
  const [status, setStatus] = useState("")
  const [job, select] = useState<Model<"JobOut">>()
  const cache = useQueryClient()
  const secure = useSecure()
  const retry = can(useSession(), "jobs.retry")
  const query = useQuery({ queryKey: ["jobs", offset, status], queryFn: () => read(api.GET(path("/jobs"), { params: { query: { offset, limit, status: status || undefined } } })) })
  return <>
    <PageHeader title="صف کارها" description="پردازش‌های پس‌زمینه، تعداد تلاش و خطاهای نهایی" />
    <Listing query={query} onPage={setOffset} filters={<StateFilter value={status} onChange={value => { setStatus(value); setOffset(0) }} states={["pending", "running", "completed", "dead_letter"]} />} columns={[
      { title: "شناسه", render: row => num(row.id) }, { title: "نوع", render: row => <bdi>{row.type}</bdi> }, { title: "وضعیت", render: row => <Status value={row.status} /> },
      { title: "تلاش‌ها", render: row => `${num(row.attempts)} از ${num(row.max_attempts)}` }, { title: "زمان اجرا", render: row => date(row.run_at) },
      { title: "عملیات", render: row => <EditButton onClick={() => select(row)} /> },
    ]} />
    {job && <Dialog title={`کار ${num(job.id)}`} onClose={() => select(undefined)}>
      <Details items={[["نوع", <bdi>{job.type}</bdi>], ["وضعیت", <Status value={job.status} />], ["آخرین خطا", job.last_error], ["ثبت کار", date(job.created_at)]]} />
      {retry && job.status === "dead_letter" && <Form action="تلاش دوباره" onSave={async () => {
        await secure(() => read(api.POST(path("/jobs/{job_id}/retry"), { params: { path: { job_id: job.id } } })))
        await cache.invalidateQueries({ queryKey: ["jobs"] })
        select(undefined)
      }}><p>در صورت مجاز بودن نوع کار، دوباره به صف اضافه می‌شود.</p></Form>}
    </Dialog>}
  </>
}

export function Audit() {
  const { offset, limit, setOffset } = usePagination()
  const [filters, setFilters] = useState({ entity: "", action: "" })
  const [selected, select] = useState<Model<"AuditOut">>()
  const query = useQuery({ queryKey: ["audit", offset, filters], queryFn: () => read(api.GET(path("/audit"), { params: { query: { offset, limit, entity: filters.entity || undefined, action: filters.action || undefined } } })) })
  return <>
    <PageHeader title="گزارش تغییرات" description="تاریخچهٔ عملیات مدیریتی و وضعیت پیش و پس از هر تغییر" />
    <Listing query={query} onPage={setOffset} filters={<form className="filter-form" onSubmit={event => {
      event.preventDefault()
      const data = new FormData(event.currentTarget)
      setFilters({ entity: string(data, "entity"), action: string(data, "action") })
      setOffset(0)
    }}>
      <Input name="entity" aria-label="نوع موجودیت" placeholder="نوع موجودیت" maxLength={80} />
      <Input name="action" aria-label="نام عملیات" placeholder="نام عملیات" maxLength={100} /><Button type="submit" variant="secondary">فیلتر</Button>
    </form>} columns={[
      { title: "زمان", render: row => date(row.at) }, { title: "عملیات", render: row => <bdi>{row.action}</bdi> },
      { title: "موجودیت", render: row => <bdi>{row.entity} {row.entity_id}</bdi> },
      { title: "عامل", render: row => <bdi>{row.actor_type} {row.actor_id ?? ""}</bdi> },
      { title: "جزئیات", render: row => <EditButton onClick={() => select(row)} /> },
    ]} />
    {selected && <Dialog title="جزئیات تغییر" onClose={() => select(undefined)}>
      <Details items={[["عملیات", <bdi>{selected.action}</bdi>], ["عامل", <bdi>{selected.actor_type} {selected.actor_id}</bdi>], ["زمان", date(selected.at)], ["شناسهٔ پیگیری", <bdi>{selected.correlation_id}</bdi>]]} />
      <div className="field-grid">
        <div><h3>قبل از تغییر</h3><pre dir="ltr">{JSON.stringify(selected.before, null, 2)}</pre></div>
        <div><h3>پس از تغییر</h3><pre dir="ltr">{JSON.stringify(selected.after, null, 2)}</pre></div>
      </div>
    </Dialog>}
  </>
}
