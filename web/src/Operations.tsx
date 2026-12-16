import { useQuery, useQueryClient } from "@tanstack/react-query"
import { AlertTriangle, Bot, CheckCircle2, CircleAlert, ClipboardList, Clock, Coins, Link2, Radio, RefreshCw, Server, ShoppingBag, UsersRound } from "lucide-react"
import { useState } from "react"
import { Link } from "react-router-dom"
import { api, path, read, type Model } from "./api/client"
import { can, useSession } from "./auth"
import { bytes, date, digits, integer, label, linkDelivery, money, num, string } from "./format"
import { EditButton, Listing } from "./Lists"
import { Button, DateText, Details, Dialog, ErrorNote, Field, Form, Input, LinkDeliverySelect, Loading, PageHeader, Section, Select, Status, Table, Textarea, usePagination } from "./ui"

const serviceLabels: Record<string, { title: string; Icon: typeof Bot }> = {
  bot: { title: "ربات فروش", Icon: Bot },
  panel: { title: "پنل اتصال", Icon: Server },
  subscription: { title: "سرویس اشتراک", Icon: Link2 },
  tunnel: { title: "تونل", Icon: Radio },
}

function serviceMeta(item: Model<"OverviewStatus">): { title: string; Icon: typeof Bot } {
  const known = serviceLabels[item.key]
  if (known) return { title: item.label?.trim() || known.title, Icon: known.Icon }
  const Icon = item.key.startsWith("tunnel:") ? Radio : item.key.startsWith("subscription") ? Link2 : Server
  return { title: item.label?.trim() || item.key, Icon }
}

export function Dashboard() {
  const q = useQuery({ queryKey: ["dashboard"], queryFn: () => read(api.GET(path("/dashboard"))) })
  const session = useSession()
  const metrics = q.data && [
    { title: "مشترکین فعال", value: num(q.data.active_services), icon: UsersRound, to: "/services", permission: "services.read" },
    { title: "فروش امروز", value: num(q.data.paid_today), icon: ShoppingBag, to: "/orders", permission: "orders.read" },
    { title: "در انتظار تحویل", value: num(q.data.pending_provisioning), icon: Clock, to: "/orders", permission: "orders.read" },
    { title: "نیازمند بررسی", value: num(q.data.attention_needed), icon: CircleAlert, to: q.data.pending_reviews > 0 ? "/payments" : "/operations", permission: q.data.pending_reviews > 0 ? "payments.read" : "jobs.read" },
  ]
  return <>
    <PageHeader title="نمای کلی" description="وضعیت فروش، سرویس‌ها و سلامت اجزای ربات"
      actions={<div className="toolbar">
        <span className="today">{q.data?.checked_at ? `آخرین بررسی: ${date(q.data.checked_at)}` : date(new Date().toISOString())}</span>
        <Button variant="secondary" disabled={q.isFetching} onClick={() => void q.refetch()}><RefreshCw size={17} /> تازه‌سازی</Button>
      </div>} />
    {q.isPending && <Loading />}<ErrorNote error={q.error} />
    {metrics && q.data && <>
      {q.data.alerts.length > 0 ? <div className="overview-alerts" role="region" aria-label="هشدارهای نیازمند توجه">
        {q.data.alerts.map(alert => <article key={alert.code} className={`alert-card alert-${alert.severity}`}>
          <div className="alert-head">
            <span className="alert-title"><AlertTriangle size={18} aria-hidden="true" />{alert.title}</span>
            <Link className="button button-secondary" to={alert.route}>بررسی و رفع</Link>
          </div>
          <div className="alert-body">
            <span><strong>علت احتمالی:</strong> {alert.cause}</span>
            <span><strong>راه رفع:</strong> {alert.action}</span>
          </div>
          {alert.detail && <details className="alert-details">
            <summary>جزئیات فنی</summary>
            <pre dir="ltr">{alert.detail}</pre>
          </details>}
        </article>)}
      </div> : <div className="notice" role="status"><CheckCircle2 size={18} aria-hidden="true" /><span>همهٔ بخش‌های پایش‌شده در وضعیت عادی هستند.</span></div>}
      <div className="metrics">{metrics.map(({ title, value, icon: Icon, to, permission }) => <article className="metric" key={title}>
        <div><span className="metric-icon"><Icon size={20} /></span><span>{title}</span></div><strong>{value}</strong>
        {can(session, permission) && <Link to={to}>مشاهدهٔ فهرست <span aria-hidden="true">←</span></Link>}
      </article>)}</div>
      <div className="dashboard-grid">
        <Section title="سلامت سرویس‌ها">
          {q.data.services_status.filter(item => item.key === "bot" || item.key === "panel" || item.state !== "unconfigured").map(item => {
            const meta = serviceMeta(item)
            const Icon = meta.Icon
            return <div className="dashboard-line" key={item.key}>
              <Icon size={18} aria-hidden="true" />
              <span>{meta.title}</span>
              <span className="muted">{item.summary}</span>
              <b><Status value={item.state} /></b>
            </div>
          })}
          <details className="overview-tech">
            <summary>جزئیات فنی</summary>
            <Details items={[
              ["صف در انتظار", num(q.data.queue_pending)],
              ["قدیمی‌ترین کار معوق", q.data.oldest_due_seconds == null ? "—" : `${num(q.data.oldest_due_seconds)} ثانیه`],
              ["کارهای ناموفق", num(q.data.dead_letter_jobs)],
              ["تعمیرات خودکار", q.data.automatic_maintenance ? "فعال" : "غیرفعال"],
              ...q.data.services_status.filter(item => item.detail).map(item => [serviceMeta(item).title, <bdi key={item.key}>{item.detail}</bdi>] as [string, React.ReactNode]),
            ]} />
          </details>
        </Section>
        <Section title="خلاصهٔ فروش و دسترسی سریع">
          <div className="dashboard-line"><Coins size={18} aria-hidden="true" /><span>مجموع سفارش‌های پرداخت‌شده</span><b>{money(q.data.paid_order_rial)}</b></div>
          <div className="dashboard-line"><UsersRound size={18} aria-hidden="true" /><span>کل کاربران ثبت‌شده</span><b>{num(q.data.users)}</b></div>
          <div className="dashboard-line"><ClipboardList size={18} aria-hidden="true" /><span>رسیدهای منتظر و تیکت‌های باز</span><b>{num(q.data.pending_reviews)} رسید · {num(q.data.open_tickets)} تیکت</b></div>
          <div className="quick-actions">
            {can(session, "orders.read") && <Link className="button button-secondary" to="/orders">فروش و سفارش‌ها</Link>}
            {can(session, "users.read") && <Link className="button button-secondary" to="/users">کاربران</Link>}
            {can(session, "services.read") && <Link className="button button-secondary" to="/services">سرویس‌ها</Link>}
            {can(session, "jobs.read") && <Link className="button button-secondary" to="/operations">وضعیت فنی</Link>}
          </div>
        </Section>
      </div>
    </>}
  </>
}

export function StateFilter({ value, onChange, states }: { value: string; onChange: (value: string) => void; states: string[] }) {
  return <Select aria-label="فیلتر وضعیت" value={value} onChange={event => onChange(event.target.value)}>
    <option value="">همهٔ وضعیت‌ها</option>{states.map(state => <option key={state} value={state}>{label(state)}</option>)}
  </Select>
}

export function Orders() {
  const { offset, limit, setOffset } = usePagination()
  const [status, setStatus] = useState("")
  const [search, setSearch] = useState("")
  const [selected, select] = useState<Model<"OrderOut">>()
  const query = useQuery({ queryKey: ["orders", offset, status, search], queryFn: () => read(api.GET(path("/orders"), { params: { query: { offset, limit, status: status || undefined, search: search || undefined } } })) })
  return <>
    <PageHeader title="سفارش‌ها" description="خریدها، تمدیدها و وضعیت پردازش سفارش" />
    <Listing query={query} onPage={setOffset} filters={<>
      <form className="filter-form" onSubmit={event => {
        event.preventDefault()
        const term = string(new FormData(event.currentTarget), "search")
        setSearch(/^[#۰-۹٠-٩\d]+$/.test(term) ? digits(term) : term)
        setOffset(0)
      }}>
        <Input name="search" aria-label="جست‌وجوی سفارش" placeholder="شمارهٔ سفارش یا نام کانفیگ" maxLength={80} />
        <Button type="submit" variant="secondary">جست‌وجو</Button>
      </form>
      <StateFilter value={status} onChange={value => { setStatus(value); setOffset(0) }} states={["created", "awaiting_payment", "paid", "provisioning", "completed", "failed", "expired", "cancelled"]} />
    </>} columns={[
      { title: "سفارش", render: row => num(row.id) }, { title: "کاربر", render: row => num(row.user_id) },
      { title: "نوع", render: row => label(row.kind) }, { title: "مبلغ نهایی", render: row => money(row.final_amount) },
      { title: "وضعیت", render: row => <Status value={row.status} /> }, { title: "زمان ثبت", render: row => <DateText value={row.created_at} /> },
      { title: "عملیات", render: row => <EditButton onClick={() => select(row)} /> },
    ]} />
    {selected && <Dialog title={`سفارش ${num(selected.id)}`} onClose={() => select(undefined)}>
      <Details items={[
        ["کاربر", num(selected.user_id)], ["پلن", num(selected.plan_id)], ["سرویس", selected.service_id ? num(selected.service_id) : "—"],
        ["وضعیت", <Status value={selected.status} />], ["مبلغ پایه", money(selected.amount)],
        ["تخفیف", money(selected.discount)], ["مبلغ نهایی", money(selected.final_amount)],
        ["ثبت سفارش", date(selected.created_at)], ["انقضا", date(selected.expires_at)],
      ]} />
      <OrderTimeline orderId={selected.id} />
    </Dialog>}
  </>
}

const timelineKinds = {
  order: "سفارش", payment: "پرداخت", topup: "شارژ کیف پول", job: "صف آماده‌سازی", service: "سرویس",
}

function OrderTimeline({ orderId }: { orderId: number }) {
  const query = useQuery({
    queryKey: ["order-timeline", orderId],
    queryFn: () => read(api.GET(path("/orders/{order_id}/timeline"), { params: { path: { order_id: orderId } } })),
  })
  const data = query.data
  return <Section title="تاریخچهٔ سفارش">
    <ErrorNote error={query.error} />
    {query.isPending && <Loading />}
    {data && <>
      <Details items={[
        ["نام کانفیگ", data.config_name ?? "—"],
        ["وضعیت سرویس", data.service_status ? <Status value={data.service_status} /> : "—"],
        ["آماده‌سازی", data.job_status ? <><Status value={data.job_status} /> · {num(data.job_attempts ?? 0)} تلاش</> : "—"],
      ]} />
      <Table rows={data.events.map((event, index) => ({ ...event, id: index }))} columns={[
        { title: "رویداد", render: event => <>{timelineKinds[event.kind]} <bdi>#{num(event.ref)}</bdi></> },
        { title: "وضعیت", render: event => <Status value={event.status} /> },
        { title: "زمان", render: event => <DateText value={event.at} /> },
      ]} />
    </>}
  </Section>
}

function ServiceUsage({ used, total }: { used: number; total?: number | null }) {
  if (!total || total <= 0) return <>{bytes(used)}</>
  const pct = Math.min(100, Math.max(0, Math.round((used * 100) / total)))
  const tone = pct >= 90 ? "bad" : pct >= 75 ? "warn" : ""
  return <div className="usage-cell">
    <span>{bytes(used)} <small className="muted">/ {bytes(total)}</small></span>
    <span className={`usage-bar ${tone}`} aria-hidden="true"><i style={{ width: `${pct}%` }} /></span>
  </div>
}

export function Services() {
  const { offset, limit, setOffset } = usePagination()
  const [status, setStatus] = useState("")
  const [search, setSearch] = useState("")
  const [selected, select] = useState<Model<"ServiceOut">>()
  const [assigning, setAssigning] = useState(false)
  const cache = useQueryClient()
  const session = useSession()
  const query = useQuery({ queryKey: ["services", offset, status, search], queryFn: () => read(api.GET(path("/services"), { params: { query: { offset, limit, status: status || undefined, search: search || undefined } } })) })
  return <>
    <PageHeader title="سرویس‌ها" description="اشتراک‌ها، مصرف، تمدید و مدیریت کامل" actions={can(session, "services.write") && <Button onClick={() => setAssigning(true)}>اتصال کانفیگ به کاربر</Button>} />
    {assigning && <Dialog title="اتصال کانفیگ به کاربر" onClose={() => setAssigning(false)}>
      <Form action="اتصال و ارسال به کاربر" cancel={() => setAssigning(false)} onSave={async data => {
        const userId = Number.parseInt(string(data, "user_id"), 10)
        if (!Number.isFinite(userId) || userId < 1) throw new Error("شناسهٔ کاربر یا تلگرام معتبر نیست.")
        await read(api.POST(path("/services/assign"), {
          body: { user_id: userId, credential: string(data, "credential") },
        }))
        await cache.invalidateQueries({ queryKey: ["services"] })
        setAssigning(false)
      }}>
        <Field label="شناسهٔ کاربر یا آیدی تلگرام"><Input name="user_id" inputMode="numeric" required placeholder="مثلاً 12 یا 5189778077…" /></Field>
        <Field label="لینک کانفیگ (vless://)، UUID یا لینک اشتراک"><Input name="credential" required placeholder="vless://… یا لینک ساب" /></Field>
      </Form>
    </Dialog>}
    <Listing query={query} onPage={setOffset} filters={<>
      <form className="filter-form" onSubmit={event => { event.preventDefault(); setSearch(string(new FormData(event.currentTarget), "search")); setOffset(0) }}>
        <Input name="search" aria-label="جست‌وجوی سرویس" placeholder="نام کانفیگ، شناسهٔ سرویس یا کاربر…" /><Button type="submit" variant="secondary">جست‌وجو</Button>
      </form>
      <StateFilter value={status} onChange={value => { setStatus(value); setOffset(0) }} states={["active", "pending", "expired", "disabled", "deleted", "failed"]} />
    </>} columns={[
      { title: "سرویس", render: row => num(row.id) },
      { title: "نام کانفیگ", render: row => <bdi>{row.config_name ?? "—"}</bdi> },
      { title: "کاربر", render: row => num(row.user_id) },
      { title: "وضعیت", render: row => <Status value={row.status} /> }, { title: "مصرف", render: row => <ServiceUsage used={row.traffic_used_cached} total={row.traffic_total} /> },
      { title: "انقضا", render: row => date(row.expires_at) }, { title: "عملیات", render: row => <EditButton onClick={() => select(row)} /> },
    ]} />
    {selected && <ServiceDetails selected={selected} close={() => select(undefined)} />}
  </>
}

function ServiceDetails({ selected, close }: { selected: Model<"ServiceOut">; close: () => void }) {
  const [tab, setTab] = useState<"info" | "manage" | "delete">("info")
  const session = useSession()
  const cache = useQueryClient()
  const editable = can(session, "services.write") && selected.status !== "deleted"
  return <Dialog title={`سرویس ${num(selected.id)}`} onClose={close}>
    <div className="toolbar">
      <Button variant={tab === "info" ? "primary" : "secondary"} onClick={() => setTab("info")}>اطلاعات</Button>
      {editable && <Button variant={tab === "manage" ? "primary" : "secondary"} onClick={() => setTab("manage")}>مدیریت و تمدید</Button>}
      {editable && !selected.deletion_requested && <Button variant={tab === "delete" ? "danger" : "secondary"} onClick={() => setTab("delete")}>حذف</Button>}
    </div>
    {tab === "info" && <Details items={[
      ["نام کانفیگ", <bdi key="cn">{selected.config_name ?? "—"}</bdi>],
      ["کاربر", num(selected.user_id)], ["پنل", num(selected.panel_id)], ["وضعیت", <Status value={selected.status} />],
      ["منشأ", selected.source === "external" ? "افزوده‌شده از پنل اتصال" : "صادرشده از ربات"],
      ["مصرف", bytes(selected.traffic_used_cached)], ["سقف حجم", bytes(selected.traffic_total)],
      ["انقضا", date(selected.expires_at)], ["آخرین همگام‌سازی", date(selected.last_synced_at)],
    ]} />}
    {tab === "manage" && editable && <>
      <Form action="اعمال تغییرات سرویس" onSave={async data => {
        const daysRaw = string(data, "add_days").trim()
        const gbRaw = string(data, "add_traffic_gb").trim()
        const enabledRaw = string(data, "enabled")
        const nameRaw = string(data, "config_name").trim()
        const body: Model<"ServiceAdjustIn"> = {
          reset_traffic: data.get("reset_traffic") === "on",
        }
        if (daysRaw) {
          const parsedDays = Number.parseInt(daysRaw, 10)
          if (!Number.isFinite(parsedDays)) throw new Error("تعداد روز معتبر نیست.")
          body.add_days = parsedDays
        }
        if (gbRaw) {
          const parsedGb = Number.parseFloat(gbRaw)
          if (!Number.isFinite(parsedGb)) throw new Error("مقدار حجم معتبر نیست.")
          body.add_traffic_gb = parsedGb
        }
        if (enabledRaw === "true") body.enabled = true
        else if (enabledRaw === "false") body.enabled = false
        if (nameRaw !== (selected.config_name ?? "")) body.config_name = nameRaw
        await read(api.PATCH(path("/services/{service_id}/adjust"), {
          params: { path: { service_id: selected.id } }, body,
        }))
        await cache.invalidateQueries({ queryKey: ["services"] })
        close()
      }}>
        <Field label="نام کانفیگ"><Input name="config_name" defaultValue={selected.config_name ?? ""} maxLength={128} /></Field>
        <div className="field-grid">
          <Field label="افزودن/کاهش روز" hint="مثلاً 30 برای تمدید ۳۰ روزه"><Input name="add_days" inputMode="numeric" dir="ltr" placeholder="0" /></Field>
          <Field label="افزودن/کاهش حجم (گیگابایت)" hint="مثلاً 20 برای افزودن ۲۰ گیگ"><Input name="add_traffic_gb" inputMode="decimal" dir="ltr" placeholder="0" /></Field>
        </div>
        <Field label="وضعیت اتصال"><Select name="enabled" defaultValue=""><option value="">بدون تغییر</option><option value="true">فعال</option><option value="false">غیرفعال</option></Select></Field>
        <label className="check"><input type="checkbox" name="reset_traffic" /> <span>صفر کردن حجم مصرفی</span></label>
      </Form>
      <Form action="ذخیرهٔ نوع لینک" onSave={async data => {
        await read(api.PATCH(path("/services/{service_id}/link-delivery"), {
          params: { path: { service_id: selected.id } }, body: { link_delivery: linkDelivery(data) },
        }))
        await cache.invalidateQueries({ queryKey: ["services"] })
        close()
      }}>
        <LinkDeliverySelect parent={selected.source === "external" ? "طبق تنظیمات ربات" : "طبق تنظیمات پلن و ربات"} value={selected.link_delivery} />
      </Form>
    </>}
    {tab === "delete" && editable && !selected.deletion_requested && <Form danger action="ثبت درخواست حذف" cancel={() => setTab("info")} onSave={async () => {
      await read(api.DELETE(path("/services/{service_id}"), { params: { path: { service_id: selected.id } } }))
      await cache.invalidateQueries({ queryKey: ["services"] })
      close()
    }}><p>درخواست حذف این سرویس از پنل اتصال و ربات در صف قرار می‌گیرد.</p></Form>}
  </Dialog>
}

export function Users() {
  const { offset, limit, setOffset } = usePagination()
  const [search, setSearch] = useState("")
  const [status, setStatus] = useState("")
  const [selected, select] = useState<Model<"UserOut">>()
  const query = useQuery({ queryKey: ["users", offset, search, status], queryFn: () => read(api.GET(path("/users"), { params: { query: { offset, limit, search: search || undefined, status: status || undefined } } })) })
  return <>
    <PageHeader title="کاربران" description="مشاهدهٔ حساب‌ها، وضعیت کاربران و سابقهٔ کیف پول" />
    <Listing query={query} onPage={setOffset} filters={<>
      <form className="filter-form" onSubmit={event => { event.preventDefault(); setSearch(string(new FormData(event.currentTarget), "search")); setOffset(0) }}>
        <Input name="search" aria-label="جست‌وجوی کاربر" placeholder="نام، شناسه یا نام کاربری" /><Button type="submit" variant="secondary">جست‌وجو</Button>
      </form>
      <StateFilter value={status} onChange={value => { setStatus(value); setOffset(0) }} states={["active", "blocked"]} />
    </>} columns={[
      { title: "کاربر", render: row => row.name ?? row.username ?? num(row.id) },
      { title: "شناسهٔ تلگرام", render: row => <bdi>{num(row.telegram_id)}</bdi> },
      { title: "وضعیت", render: row => <Status value={row.status} /> }, { title: "اعتبار", render: row => num(row.trust_level) },
      { title: "موجودی", render: row => money(row.balance_cached) }, { title: "عملیات", render: row => <EditButton onClick={() => select(row)} /> },
    ]} />
    {selected && <UserDetails user={selected} close={() => select(undefined)} />}
  </>
}
function UserDetails({ user, close }: { user: Model<"UserOut">; close: () => void }) {
  const [mode, setMode] = useState<"info" | "services" | "edit" | "wallet">("info")
  const [adjust, setAdjust] = useState(false)
  const [assigning, setAssigning] = useState(false)
  const [key, setKey] = useState(() => crypto.randomUUID())
  const session = useSession()
  const cache = useQueryClient()
  const { offset, limit, setOffset } = usePagination()
  const user_id = user.id
  const detail = useQuery({ queryKey: ["users", user_id], queryFn: () => read(api.GET(path("/users/{user_id}"), { params: { path: { user_id } } })) })
  const row = detail.data ?? user
  const wallet = useQuery({ queryKey: ["wallet", user_id, offset], enabled: mode === "wallet", queryFn: () => read(api.GET(path("/users/{user_id}/wallet"), { params: { path: { user_id }, query: { offset, limit } } })) })
  const userServices = useQuery({ queryKey: ["services", "user", user_id, offset], enabled: mode === "services", queryFn: () => read(api.GET(path("/services"), { params: { query: { user_id, offset, limit } } })) })
  return <Dialog title={row.name ?? row.username ?? `کاربر ${num(user_id)}`} onClose={close}>
    <div className="toolbar">
      <Button variant={mode === "info" ? "primary" : "secondary"} onClick={() => setMode("info")}>حساب</Button>
      {can(session, "services.read") && <Button variant={mode === "services" ? "primary" : "secondary"} onClick={() => { setMode("services"); setOffset(0) }}>سرویس‌ها</Button>}
      <Button variant={mode === "wallet" ? "primary" : "secondary"} onClick={() => { setMode("wallet"); setOffset(0) }}>دفتر کیف پول</Button>
      {can(session, "users.write") && <Button variant={mode === "edit" ? "primary" : "secondary"} onClick={() => setMode("edit")}>ویرایش حساب</Button>}
    </div>
    {mode === "info" && <Details items={[
      ["شناسهٔ تلگرام", num(row.telegram_id)], ["نام کاربری", row.username], ["وضعیت", <Status value={row.status} />], ["سطح اعتماد", num(row.trust_level)],
      ["موجودی", money(row.balance_cached)], ["تعداد تخلف‌های رسید", num(row.receipt_strikes)], ["محدودیت رسید تا", date(row.receipt_restricted_until)],
      ["یادداشت", row.admin_note], ["عضویت", date(row.created_at)],
    ]} />}
    {mode === "edit" && <Form onSave={async data => {
      await read(api.PATCH(path("/users/{user_id}"), {
        params: { path: { user_id } }, body: {
          status: string(data, "status") as "active" | "blocked", trust_level: integer(data.get("trust")), admin_note: string(data, "note"),
        },
      }))
      await cache.invalidateQueries({ queryKey: ["users"] })
      setMode("info")
    }}>
      <Field label="وضعیت"><Select name="status" defaultValue={row.status}><option value="active">فعال</option><option value="blocked">مسدود</option></Select></Field>
      <Field label="سطح اعتماد"><Input name="trust" inputMode="numeric" dir="ltr" defaultValue={row.trust_level} required /></Field>
      <Field label="یادداشت مدیر"><Textarea name="note" defaultValue={row.admin_note ?? ""} maxLength={4000} /></Field>
    </Form>}
    {mode === "services" && <>
      <Listing query={userServices} onPage={setOffset} columns={[
        { title: "سرویس", render: entry => num(entry.id) },
        { title: "نام کانفیگ", render: entry => <bdi>{entry.config_name ?? "—"}</bdi> },
        { title: "وضعیت", render: entry => <Status value={entry.status} /> },
        { title: "مصرف", render: entry => bytes(entry.traffic_used_cached) },
        { title: "انقضا", render: entry => date(entry.expires_at) },
      ]} />
      {can(session, "services.write") && (assigning ? <Form action="اتصال و ارسال به کاربر" cancel={() => setAssigning(false)} onSave={async data => {
        await read(api.POST(path("/services/assign"), {
          body: { user_id, credential: string(data, "credential") },
        }))
        await Promise.all([
          cache.invalidateQueries({ queryKey: ["services", "user", user_id] }),
          cache.invalidateQueries({ queryKey: ["services"] }),
        ])
        setAssigning(false)
      }}>
        <Field label="لینک کانفیگ (vless://)، UUID یا لینک اشتراک"><Input name="credential" required placeholder="vless://... یا لینک ساب" /></Field>
      </Form> : <Button onClick={() => setAssigning(true)}>اتصال کانفیگ به این کاربر</Button>)}
    </>}
    {mode === "wallet" && <>
      <Listing query={wallet} onPage={setOffset} columns={[
        { title: "تغییر", render: entry => money(entry.delta) }, { title: "مانده", render: entry => money(entry.balance_after) },
        { title: "دلیل", render: entry => label(entry.reason) }, { title: "زمان", render: entry => date(entry.created_at) },
      ]} />
      {can(session, "wallet.adjust") && (adjust ? <Form action="ثبت تغییر موجودی" cancel={() => setAdjust(false)} onSave={async data => {
        const amount = integer(data.get("amount"))
        if (!amount) throw new Error("مبلغ تغییر موجودی باید غیرصفر باشد.")
        await read(api.POST(path("/users/{user_id}/wallet"), { params: { path: { user_id } }, body: { amount, reason: string(data, "reason"), key } }))
        await Promise.all([cache.invalidateQueries({ queryKey: ["wallet", user_id] }), cache.invalidateQueries({ queryKey: ["users"] })])
        setAdjust(false)
        setKey(crypto.randomUUID())
      }}>
        <Field label="تغییر موجودی به ریال" hint="برای کسر موجودی مبلغ منفی وارد کنید."><Input name="amount" dir="ltr" required /></Field>
        <Field label="دلیل"><Input name="reason" maxLength={300} required /></Field>
      </Form> : <Button onClick={() => setAdjust(true)}>تغییر موجودی</Button>)}
    </>}
  </Dialog>
}
