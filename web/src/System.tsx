import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import { api, path, read, selectedBot, type Model } from "./api/client"
import { can, useSession } from "./auth"
import { date, digits, integer, num, optionalInteger, rialsFromToman, string, toman, tomanInput } from "./format"
import { EditButton, Listing } from "./Lists"
import { StateFilter } from "./Operations"
import { useWording } from "./preferences"
import { Button, Check, Details, Dialog, ErrorNote, Field, Form, Input, Loading, PageHeader, Section, Select, Status, Table, Textarea, usePagination } from "./ui"

const settingsLabels: Record<string, string> = {
  receipt_retention_days: "مدت نگهداری تصویر رسید به روز",
  backup_retention_days: "مدت نگهداری بکاپ به روز",
  receipt_review_mode: "روش بررسی رسید", receipt_risk_policy: "سیاست ریسک رسید",
  maintenance_mode: "حالت تعمیرات", force_join_channels: "کانال‌های عضویت اجباری",
  default_language: "زبان پیش‌فرض", currency_display: "واحد نمایش مبلغ",
  plan_button_style: "نمایش دکمهٔ خرید پلن",
  link_delivery: "نوع لینک اتصال پیش‌فرض",
  panel_subscription: "تحویل با آدرس فعلی ساب و نام کلاینت پنل",
  config_name_prefix_mode: "نوع پیشوند نام کانفیگ", config_name_suffix_mode: "نوع پسوند نام کانفیگ",
  config_name_prefix: "پیشوند دلخواه نام کانفیگ", config_name_suffix: "پسوند دلخواه نام کانفیگ",
  config_name_random_mode: "شناسهٔ تصادفی نام کانفیگ",
  config_name_random_position: "جایگاه شناسهٔ تصادفی",
  config_name_random_length: "طول شناسهٔ تصادفی",
  config_stats_mode: "حجم و زمان در پیام ساب یا کانفیگ تکی",
  plan_families: "دسته‌های اشتراک",
  payment_window_minutes: "مهلت پرداخت به دقیقه", bot_feature_flags: "قابلیت‌های فعال ربات",
  unique_amount_min_rials: "حداقل اختلاف مبلغ اختصاصی", unique_amount_max_rials: "حداکثر اختلاف مبلغ اختصاصی",
  wallet_topup_amounts_rial: "مبالغ پیشنهادی شارژ کیف پول", trial_plan_id: "شناسهٔ پلن آزمایشی",
  trial_cooldown_hours: "فاصلهٔ مجاز دریافت اشتراک آزمایشی", expiry_warning_days: "مهلت هشدار انقضا",
  traffic_warning_percent: "آستانهٔ هشدار مصرف حجم", bot_alert_chat_ids: "شناسهٔ چت‌های دریافت هشدار",
  telegram_admin_topics: "تاپیک‌های گزارش تلگرام",
  tunnel_status_url: "آدرس وضعیت تونل (اختیاری)",
  subscription_status_url: "آدرس وضعیت سرویس اشتراک (اختیاری)",
  referral_program: "برنامهٔ معرفی دوستان", join_campaigns: "کمپین‌های عضویت اجباری",
  welcome_discount: "کد خودکار اولین خرید",
}
const englishSettings: Record<string, string> = {
  receipt_retention_days: "Receipt image retention (days)", backup_retention_days: "Backup retention (days)",
  receipt_review_mode: "Receipt review mode", receipt_risk_policy: "Receipt risk policy",
  maintenance_mode: "Maintenance mode", force_join_channels: "Required Telegram channels",
  default_language: "Default customer language", currency_display: "Display currency",
  plan_button_style: "Plan button format",
  link_delivery: "Default connection link",
  panel_subscription: "Use current subscription base and panel client name",
  config_name_prefix_mode: "Config prefix mode", config_name_suffix_mode: "Config suffix mode",
  config_name_prefix: "Custom config prefix", config_name_suffix: "Custom config suffix",
  config_name_random_mode: "Config random tag",
  config_name_random_position: "Random tag placement",
  config_name_random_length: "Random tag length",
  config_stats_mode: "Usage in the subscription message or direct config",
  plan_families: "Subscription families",
  payment_window_minutes: "Payment window (minutes)", bot_feature_flags: "Bot feature flags",
  unique_amount_min_rials: "Minimum unique payment offset", unique_amount_max_rials: "Maximum unique payment offset",
  wallet_topup_amounts_rial: "Suggested wallet top-ups", trial_plan_id: "Trial plan ID",
  trial_cooldown_hours: "Trial cooldown (hours)", expiry_warning_days: "Expiry notice (days)",
  traffic_warning_percent: "Usage notice threshold (%)", bot_alert_chat_ids: "Alert chat IDs",
  telegram_admin_topics: "Telegram report topics",
  tunnel_status_url: "Tunnel status URL (optional)",
  subscription_status_url: "Subscription service status URL (optional)",
  referral_program: "Referral program",
  join_campaigns: "Required membership campaigns", welcome_discount: "First-order discount code",
}
const topicSetting = "telegram_admin_topics"
const topupSetting = "wallet_topup_amounts_rial"
const topicLabels = {
  receipts: "رسیدها",
  sales: "خرید و تمدید",
  errors: "خطاها و سلامت پنل",
  daily: "خلاصهٔ روزانه",
  backups: "بکاپ‌ها",
}
const englishTopics = { receipts: "Receipts", sales: "Sales and renewals", errors: "Errors and panel health", daily: "Daily summary", backups: "Backups" }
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
  const word = useWording()
  const [testing, setTesting] = useState<Topic>()
  const [tested, setTested] = useState<Topic>()
  const [error, setError] = useState<unknown>(null)
  async function testTopic(topic: Topic) {
    setTesting(topic)
    setTested(undefined)
    setError(null)
    try {
      await read(api.POST(path("/settings/telegram-topics/{topic}/test"), { params: { path: { topic } } }))
      setTested(topic)
    } catch (failure) {
      setError(failure)
    } finally {
      setTesting(undefined)
    }
  }
  return <>
    <p>{word("ربات را به گروه اضافه کنید. برای گرفتن شناسه‌ها، مالک می‌تواند دستور", "Add the bot to the group. The owner can run")} <bdi dir="ltr">/topic_id</bdi> {word("را در همان تاپیک بزند. برای تاپیک عمومی شناسهٔ ۱ را وارد کنید. هر دو شناسه را خالی بگذارید تا گزارش غیرفعال شود.", "in the topic to get both IDs. Use topic ID 1 for General. Leave both IDs blank to disable a report.")}</p>
    <ErrorNote error={error} />
    {topicNames.map(topic => <fieldset key={topic} className="topic-route">
      <legend>{word(topicLabels[topic], englishTopics[topic])}</legend>
      <div className="field-grid">
        <Field label={word("شناسهٔ گروه", "Group ID")}><Input name={`${topic}_chat`} dir="ltr" defaultValue={routes[topic]?.chat_id} placeholder="-100…" /></Field>
        <Field label={word("شناسهٔ تاپیک", "Topic ID")}><Input name={`${topic}_thread`} dir="ltr" inputMode="numeric" defaultValue={routes[topic]?.thread_id} /></Field>
      </div>
      {routes[topic] && <Button variant="secondary" disabled={testing !== undefined} onClick={() => void testTopic(topic)}>
        {word("ارسال آزمایشی به مقصد ذخیره‌شده", "Send a test to the saved destination")}
      </Button>}
      {tested === topic && <p role="status">{word(`پیام آزمایشی «${topicLabels[topic]}» در صف ارسال است.`, `A test message for ${englishTopics[topic]} is queued.`)}</p>}
    </fieldset>)}
  </>
}
const settingChoices: Record<string, Record<string, string>> = {
  receipt_review_mode: { manual: "دستی", assisted: "با کمک OCR", auto_approve: "تأیید خودکار طبق سیاست ریسک" },
  default_language: { fa: "فارسی", en: "انگلیسی" },
  currency_display: { rial: "ریال", toman: "تومان" },
  plan_button_style: { name: "نام و قیمت", details: "حجم، مدت و قیمت", both: "نام، حجم، مدت و قیمت" },
  link_delivery: { subscription: "لینک اشتراک", config: "فقط لینک تکی کانفیگ" },
  config_name_prefix_mode: { custom: "متن دلخواه", random_digits: "عدد تصادفی", random_alpha: "حرف و عدد تصادفی", invoice: "شماره فاکتور", off: "خاموش" },
  config_name_suffix_mode: { custom: "متن دلخواه", random_digits: "عدد تصادفی", random_alpha: "حرف و عدد تصادفی", invoice: "شماره فاکتور", off: "خاموش" },
  config_name_random_mode: { off: "خاموش", digits: "عدد تصادفی", alpha: "حرف و عدد تصادفی" },
  config_name_random_position: { suffix: "پسوند (انتهای نام)", prefix: "پیشوند (ابتدای نام)" },
  config_stats_mode: {
    off: "خاموش (فقط خلاصه)",
    inline: "درون نام کانفیگ",
    separate: "بخش جداگانه (سبک رمناویو)",
    both: "هر دو (درون نام + بخش جداگانه)",
  },
}
const englishChoices: Record<string, string> = {
  manual: "Manual", assisted: "OCR-assisted", auto_approve: "Auto-approve under risk policy",
  fa: "Persian", en: "English", rial: "Rial", toman: "Toman",
  name: "Name and price", details: "Data, duration and price", both: "Name, data, duration and price",
  subscription: "Subscription link", config: "Single config link only",
  off: "Off", digits: "Random digits", alpha: "Alphanumeric", suffix: "Suffix", prefix: "Prefix",
  custom: "Custom text", random_digits: "Random digits", random_alpha: "Alphanumeric", invoice: "Invoice number",
  inline: "Inline in name", separate: "Separate Remnawave-style line",
  true: "Enabled", false: "Disabled", null: "Not configured",
}
const groups = [
  {
    title: "رفتار ربات",
    en: "Bot behavior",
    keys: [
      "maintenance_mode",
      "default_language",
      "currency_display",
      "plan_button_style",
      "link_delivery",
      "panel_subscription",
      "config_name_prefix_mode",
      "config_name_prefix",
      "config_name_suffix_mode",
      "config_name_suffix",
      "config_name_random_mode",
      "config_name_random_position",
      "config_name_random_length",
      "config_stats_mode",
      "force_join_channels",
      "bot_feature_flags",
      "trial_plan_id",
      "trial_cooldown_hours",
    ],
  },
  { title: "پرداخت و رسید", en: "Payments and receipts", keys: ["payment_window_minutes", "wallet_topup_amounts_rial", "receipt_review_mode", "receipt_risk_policy", "unique_amount_min_rials", "unique_amount_max_rials", "receipt_retention_days"] },
  { title: "هشدار و گزارش", en: "Alerts and reports", keys: ["expiry_warning_days", "traffic_warning_percent", "bot_alert_chat_ids", topicSetting, "tunnel_status_url", "subscription_status_url", "backup_retention_days"] },
]
const grouped = new Set(groups.flatMap(group => group.keys))

function listValues(input: string) {
  return input.split(/[,،\n]/).map(value => value.trim()).filter(Boolean)
}
function display(value: unknown) {
  if (typeof value === "boolean") return value ? "فعال" : "غیرفعال"
  if (typeof value === "number") return num(value)
  if (typeof value === "string") return value
  if (value == null) return "تنظیم نشده"
  if (Array.isArray(value) && value.every(item => typeof item === "number" || typeof item === "string")) {
    return value.length ? value.join("، ") : "تنظیم نشده"
  }
  return JSON.stringify(value) ?? "—"
}

export function Settings() {
  const word = useWording()
  const settingName = (key: string) => word(settingsLabels[key] ?? key, englishSettings[key])
  const [setting, select] = useState<Model<"SettingOut">>()
  const [saved, setSaved] = useState("")
  const cache = useQueryClient()
  const write = can(useSession(), "settings.write")
  const query = useQuery({ queryKey: ["settings"], queryFn: () => read(api.GET(path("/settings"))) })
  const choices = setting && settingChoices[setting.key]
  const isList = setting?.type === "string_list" || setting?.type === "integer_list"
  const isAffix = setting?.key === "config_name_prefix" || setting?.key === "config_name_suffix"
  return <>
    <PageHeader title={word("تنظیمات ربات", "Bot settings")} description={word("مقادیر عملیاتی ربات، بررسی رسید و محدودیت‌ها", "Bot behavior, receipt review and operational limits")} />
    <ErrorNote error={query.error} />{query.isPending && <Loading />}
    {saved && <p role="status" className="notice">{saved}</p>}
    {query.data && !write && <p>{word("نقش فعلی اجازهٔ مشاهدهٔ تنظیمات را دارد.", "Your role has read-only access to these settings.")}</p>}
    {query.data && [...groups, { title: "سایر تنظیمات", en: "Other settings", keys: query.data.filter(row => !grouped.has(row.key)).map(row => row.key) }].map(group => <Section key={group.title} title={word(group.title, group.en)}>
      <div className="settings-table"><Table rows={group.keys.flatMap(key => {
        if (key === "panel_subscription" && !selectedBot) return []
        const row = query.data?.find(item => item.key === key)
        return row ? [{ ...row, id: row.key }] : []
      })} columns={[
        { title: word("تنظیم", "Setting"), render: row => <strong>{settingName(row.key)}</strong> },
        { title: word("مقدار", "Value"), render: row => row.key === topicSetting
          ? topicNames.filter(topic => (row.value as Routes)?.[topic]).map(topic => word(topicLabels[topic], englishTopics[topic])).join(word("، ", ", ")) || word("تنظیم نشده", "Not configured")
          : row.key === topupSetting && Array.isArray(row.value)
          ? <bdi>{row.value.map(value => word(toman(Number(value)), `${tomanInput(Number(value))} tomans`)).join(word("، ", ", "))}</bdi>
          : <bdi>{word(settingChoices[row.key]?.[String(row.value)] ?? display(row.value), englishChoices[String(row.value)])}</bdi> },
        ...(write ? [{ title: word("عملیات", "Actions"), render: (row: Model<"SettingOut">) => <EditButton onClick={() => select(row)}>{word("ویرایش", "Edit")}</EditButton> }] : []),
      ]} /></div>
    </Section>)}
    {setting && <Dialog title={settingName(setting.key)} onClose={() => select(undefined)}>
      <Form action={word("ذخیره", "Save")} cancel={() => select(undefined)} onSave={async data => {
        let value: unknown
        if (setting.key === topicSetting) value = readRoutes(data)
        else if (setting.key === topupSetting) {
          const amounts = string(data, "value").split(/\r?\n/).map(line => line.trim()).filter(Boolean).map(rialsFromToman)
          if (!amounts.length || amounts.some(amount => amount <= 0) || new Set(amounts).size !== amounts.length) {
            throw new Error(word("دست‌کم یک مبلغ مثبت وارد کنید. مبلغ تکراری را بردارید.", "Enter at least one positive amount. Remove duplicate amounts."))
          }
          value = amounts
        }
        else if (typeof setting.value === "boolean") value = data.has("value")
        else if (setting.key === "trial_plan_id") value = optionalInteger(data.get("value"))
        else if (setting.type === "integer") value = integer(data.get("value"))
        else if (setting.type === "integer_list") value = listValues(string(data, "value")).map(integer)
        else if (setting.type === "string_list") value = listValues(string(data, "value"))
        else if (setting.type === "string") value = string(data, "value")
        else {
          try { value = JSON.parse(string(data, "value")) as unknown } catch { throw new Error("مقدار را در قالب JSON معتبر وارد کنید.") }
        }
        const updated = await read(api.PUT(path("/settings/{key}"), { params: { path: { key: setting.key } }, body: { value } }))
        cache.setQueryData<Model<"SettingOut">[]>(["settings"], current => current?.map(row => row.key === updated.key ? updated : row))
        setSaved(word(`«${settingName(setting.key)}» ذخیره شد.`, `${settingName(setting.key)} saved.`))
        select(undefined)
      }}>
        {setting.key === topicSetting ? <TopicFields routes={(setting.value ?? {}) as Routes} /> :
          setting.key === topupSetting ? <Field label={word("مبالغ به تومان", "Amounts in tomans")} hint={word("هر مبلغ را در یک خط بنویسید. مثلاً ۵۰٬۰۰۰ برای پنجاه هزار تومان.", "Enter one amount per line. For example, 50,000 for fifty thousand tomans.")}>
            <Textarea name="value" dir="ltr" defaultValue={Array.isArray(setting.value) ? setting.value.map(value => tomanInput(Number(value))).join("\n") : ""} required />
          </Field> :
          isAffix ? <Field label={word("مقدار", "Value")} hint={word("تا ۱۶ نویسه. خالی یعنی این بخش به نام کانفیگ اضافه نشود.", "Up to 16 characters. Leave empty to omit this part of the name.")}>
            <Input name="value" maxLength={16} dir="auto" defaultValue={String(setting.value ?? "")} />
          </Field> :
          typeof setting.value === "boolean" ? <Check name="value" defaultChecked={setting.value}>{word("فعال", "Enabled")}</Check> :
          choices ? <Field label={word("مقدار", "Value")}><Select name="value" defaultValue={String(setting.value)}>
            {Object.entries(choices).map(([value, title]) => <option value={value} key={value}>{word(title, englishChoices[value])}</option>)}
          </Select></Field> :
          isList ? <Field label="مقادیر" hint="هر مورد را در یک خط بنویسید."><Textarea name="value" dir="ltr" defaultValue={Array.isArray(setting.value) ? setting.value.join("\n") : ""} /></Field> :
          setting.type === "integer" || setting.type === "string"
            ? <Field label="مقدار" hint={setting.key === "trial_plan_id" ? "خالی یعنی اشتراک آزمایشی غیرفعال است." : undefined}><Input name="value" dir="ltr" inputMode={setting.type === "integer" ? "numeric" : undefined} defaultValue={setting.value == null ? "" : String(setting.value)} required={setting.type === "integer" && setting.key !== "trial_plan_id"} /></Field>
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
        await read(api.POST(path("/jobs/{job_id}/retry"), { params: { path: { job_id: job.id } } }))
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
