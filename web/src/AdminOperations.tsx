import { useQuery, useQueryClient } from "@tanstack/react-query"
import { Activity, ClipboardList, HardDrive, LifeBuoy, Megaphone, RefreshCw } from "lucide-react"
import { useState } from "react"
import { api, path, read, type Model } from "./api/client"
import { can, useSecure, useSession } from "./auth"
import { date, digits, num, string } from "./format"
import { EditButton, Listing } from "./Lists"
import { Button, Details, Dialog, Empty, ErrorNote, Field, Form, Input, Loading, PageHeader, Pager, Section, Select, Status, Table, Textarea, usePagination } from "./ui"

const reportLabels: Record<string, string> = {
  "panel.health": "تغییر وضعیت پنل",
  "panel.reconcile": "اختلاف پنل و دیتابیس",
  "maintenance.automatic": "تغییر حالت تعمیرات خودکار",
  "receipt.retention": "پاک‌سازی تصاویر رسید",
  "backup.completed": "تکمیل نسخهٔ پشتیبان",
}

export function useOperationsOverview() {
  return useQuery({ queryKey: ["operations"], queryFn: () => read(api.GET(path("/operations"))) })
}

export function OperationsMetrics({ data }: { data: Model<"OperationsOut"> }) {
  const metrics = [
    { title: "کارهای صف", value: data.queue_pending, Icon: ClipboardList },
    { title: "در حال پردازش", value: data.queue_running, Icon: Activity },
    { title: "تیکت‌های باز", value: data.open_tickets, Icon: LifeBuoy },
    { title: "ارسال‌های فعال", value: data.active_broadcasts, Icon: Megaphone },
  ]
  return <div className="metrics">{metrics.map(({ title, value, Icon }) => <article className="metric" key={title}>
    <div><span className="metric-icon"><Icon size={20} /></span><span>{title}</span></div>
    <strong>{num(value)}</strong>
  </article>)}</div>
}

export function OperationsCenter() {
  const query = useOperationsOverview()
  const data = query.data
  return <>
    <PageHeader title="وضعیت عملیات" description="پایش اتصال، تطبیق داده‌ها و گزارش‌های نگهداری"
      actions={<Button variant="secondary" onClick={() => void query.refetch()}><RefreshCw size={17} /> تازه‌سازی</Button>} />
    <ErrorNote error={query.error} />{query.isPending && <Loading />}
    {data && <>
      <OperationsMetrics data={data} />
      <div className="dashboard-grid">
        <Section title="حالت تعمیرات">
          <div className="dashboard-line"><span>تعمیرات دستی</span><Status value={data.manual_maintenance ? "active" : "disabled"} /></div>
          <div className="dashboard-line"><span>تعمیرات خودکار</span><Status value={data.automatic_maintenance ? "active" : "disabled"} /></div>
        </Section>
        <Section title="تطبیق کیف پول">
          {data.wallet_report ? <>
            <div className="dashboard-line"><span>آخرین بررسی</span><b>{date(data.wallet_report.at)}</b></div>
            <div className="dashboard-line"><span>موجودی‌های دارای اختلاف</span><b>{num(Number((data.wallet_report.after as { mismatch_count?: number } | null)?.mismatch_count ?? 0))}</b></div>
          </> : <Empty>اولین بررسی دوره‌ای هنوز ثبت نشده است.</Empty>}
        </Section>
      </div>
      <Section title="پایش پنل‌ها">
        <Table rows={data.panels} columns={[
          { title: "پنل", render: row => row.name },
          { title: "وضعیت", render: row => <Status value={row.health_state} /> },
          { title: "پاسخ‌گویی", render: row => row.health_latency_ms === null ? "—" : `${num(row.health_latency_ms)} میلی‌ثانیه` },
          { title: "آخرین بررسی", render: row => date(row.health_at) },
        ]} />
      </Section>
      <Section title="آخرین گزارش‌ها"><Table rows={data.recent_reports} columns={[
        { title: "عنوان", render: row => reportLabels[row.action] ?? row.action },
        { title: "شناسه", render: row => <bdi>{row.entity_id ?? "—"}</bdi> },
        { title: "زمان", render: row => date(row.at) },
        { title: "جزئیات", render: row => <bdi>{JSON.stringify(row.after)}</bdi> },
      ]} /></Section>
    </>}
  </>
}

type Ticket = Model<"TicketOut">

export function Tickets() {
  const { offset, limit, setOffset } = usePagination()
  const [filter, setFilter] = useState<"open" | "closed" | "">("open")
  const [selected, select] = useState<Ticket>()
  const query = useQuery({
    queryKey: ["tickets", "list", filter, offset],
    queryFn: () => read(api.GET(path("/tickets"), { params: { query: { offset, limit, status: filter || undefined } } })),
  })
  return <>
    <PageHeader title="تیکت‌های پشتیبانی" description="درخواست‌های تلگرام و پیام‌های ردوبدل‌شده با کاربران"
      actions={<Button variant="secondary" onClick={() => void query.refetch()}><RefreshCw size={17} /> تازه‌سازی</Button>} />
    <Listing query={query} onPage={setOffset} filters={<Select aria-label="وضعیت تیکت" value={filter} onChange={e => {
      setFilter(e.target.value as typeof filter); setOffset(0)
    }}><option value="">همه</option><option value="open">باز</option><option value="closed">بسته</option></Select>} columns={[
      { title: "تیکت", render: row => num(row.id) }, { title: "شناسهٔ کاربر", render: row => num(row.user_id) },
      { title: "وضعیت", render: row => <Status value={row.status} /> }, { title: "آخرین پیام", render: row => date(row.updated_at) },
      { title: "عملیات", render: row => <EditButton onClick={() => select(row)}>گفت‌وگو</EditButton> },
    ]} />
    {selected && <TicketThread key={selected.id} ticket={selected} close={() => select(undefined)} />}
  </>
}

function TicketThread({ ticket, close }: { ticket: Ticket; close: () => void }) {
  const cache = useQueryClient()
  const [current, setCurrent] = useState(ticket)
  const [requestKey, setRequestKey] = useState(() => crypto.randomUUID())
  const [changing, setChanging] = useState(false)
  const { offset, limit, setOffset } = usePagination()
  const params = { ticket_id: ticket.id }
  const threadKey = ["tickets", "messages", ticket.id]
  const query = useQuery({ queryKey: [...threadKey, offset], queryFn: () => read(api.GET(path("/tickets/{ticket_id}/messages"),
    { params: { path: params, query: { offset, limit } } },
  )) })
  async function refresh() {
    await Promise.all([cache.invalidateQueries({ queryKey: ["tickets", "list"] }), cache.invalidateQueries({ queryKey: threadKey })])
  }
  return <Dialog title={`تیکت ${num(ticket.id)}`} onClose={close}>
    <Details items={[["کاربر", num(ticket.user_id)], ["وضعیت", <Status value={current.status} />]]} />
    <ErrorNote error={query.error} />{query.isPending && <Loading />}
    {query.data && <>
      <div className="support-thread">{[...query.data.items].reverse().map(item => <article className="support-message" key={item.id}>
        <header><strong>{item.admin_id === null ? "کاربر" : "پشتیبانی"}</strong><time dateTime={item.created_at}>{date(item.created_at)}</time></header>
        <p dir="auto">{item.body}</p>
      </article>)}</div>
      <Pager {...query.data} onChange={setOffset} />
    </>}
    {current.status === "open" && <Form action="ارسال پاسخ" onSave={async data => {
      await read(api.POST(path("/tickets/{ticket_id}/messages"), { params: { path: params }, body: { body: string(data, "body"), key: requestKey } }))
      setRequestKey(crypto.randomUUID())
      setOffset(0)
      await refresh()
    }} key={requestKey}><Field label="پاسخ به کاربر"><Textarea name="body" required maxLength={2000} /></Field></Form>}
    {changing ? <Form action={current.status === "open" ? "بستن تیکت" : "بازکردن تیکت"} cancel={() => setChanging(false)} onSave={async () => {
      const result = await read(api.PATCH(path("/tickets/{ticket_id}"), { params: { path: params },
        body: { status: current.status === "open" ? "closed" : "open" } }))
      setCurrent(result)
      setChanging(false)
      await refresh()
    }}><p>{current.status === "open" ? "گفت‌وگو بسته می‌شود و کاربر می‌تواند پیام‌های قبلی را بخواند." : "ارسال پیام در این گفت‌وگو دوباره فعال می‌شود."}</p></Form> :
      <div><Button variant="secondary" onClick={() => setChanging(true)}>{current.status === "open" ? "تغییر وضعیت به بسته" : "بازگشایی تیکت"}</Button></div>}
  </Dialog>
}

type Campaign = Model<"BroadcastOut">
type Segment = Model<"BroadcastInput">["segment"]
const segments: Record<Segment, string> = {
  all: "همهٔ کاربران فعال", expiring: "نزدیک انقضا", expired: "اشتراک منقضی",
  inactive: "کاربر غیرفعال", plan: "بر اساس پلن", location: "بر اساس موقعیت",
}
type DeliveryState = "pending" | "sending" | "sent" | "failed" | "uncertain" | "cancelled"
const deliveryStates: Record<DeliveryState, string> = {
  pending: "در صف", sending: "در حال ارسال", sent: "ارسال شد", failed: "ناموفق",
  uncertain: "نامطمئن", cancelled: "لغوشده",
}
const failures: Record<string, string> = {
  blocked: "کاربر مسدود است", rejected: "تلگرام پیام را نپذیرفت",
  rate_limit: "مهلت تلاش‌های ارسال تمام شد", interrupted: "پردازش در حین ارسال قطع شد",
  delivery_unknown: "وضعیت دریافت از تلگرام مشخص نیست",
}
const tehranMinute = new Intl.DateTimeFormat("sv-SE", {
  timeZone: "Asia/Tehran", year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", hourCycle: "h23",
})

export function Broadcasts() {
  const { offset, limit, setOffset } = usePagination()
  const [selected, select] = useState<Campaign | "new">()
  const write = can(useSession(), "broadcasts.write")
  const query = useQuery({ queryKey: ["broadcasts", offset], queryFn: () => read(api.GET(path("/broadcasts"), { params: { query: { offset, limit } } })) })
  const close = () => select(undefined)
  return <>
    <PageHeader title="ارسال گروهی" description="زمان‌بندی پیام تلگرام و پیگیری دریافت هر مخاطب"
      actions={<div className="toolbar">
        <Button variant="secondary" onClick={() => void query.refetch()}><RefreshCw size={17} /> تازه‌سازی</Button>
        {write && <Button onClick={() => select("new")}>پیام جدید</Button>}
      </div>} />
    <Listing query={query} onPage={setOffset} columns={[
      { title: "ارسال", render: row => num(row.id) }, { title: "مخاطبان", render: row => segments[row.segment] },
      { title: "زمان ارسال", render: row => date(row.run_at) }, { title: "وضعیت", render: row => <Status value={row.status} /> },
      { title: "تحویل موفق", render: row => num(row.counts?.sent ?? 0) },
      { title: "عملیات", render: row => <EditButton onClick={() => select(row)}>گزارش ارسال</EditButton> },
    ]} />
    {selected === "new" && <BroadcastEditor close={close} />}
    {selected && selected !== "new" && <BroadcastDetails campaign={query.data?.items.find(row => row.id === selected.id) ?? selected}
      write={write} close={close} />}
  </>
}

function BroadcastEditor({ close }: { close: () => void }) {
  const [segment, setSegment] = useState<Segment>("all")
  const [filter, setFilter] = useState("")
  const [key] = useState(() => crypto.randomUUID())
  const secure = useSecure()
  const cache = useQueryClient()
  const catalog = can(useSession(), "catalog.read", "catalog.write")
  const plans = useQuery({ queryKey: ["broadcast-plan-options"], enabled: catalog && segment === "plan",
    queryFn: () => read(api.GET(path("/plans"), { params: { query: { limit: 100 } } })) })
  const locations = useQuery({ queryKey: ["broadcast-location-options"], enabled: catalog && segment === "location",
    queryFn: () => read(api.GET(path("/locations"), { params: { query: { limit: 100 } } })) })
  const options = segment === "plan" ? plans.data?.items : locations.data?.items
  const numeric = /^[0-9]+$/.test(digits(filter)) ? Number(digits(filter)) : NaN
  const filterValue = Number.isSafeInteger(numeric) ? numeric : null
  const selection = segment !== "expired" && segment !== "all"
  const preview = useQuery({
    queryKey: ["broadcast-audience", segment, filterValue],
    enabled: !selection || filterValue !== null && filterValue > 0 &&
      (segment !== "expiring" && segment !== "inactive" || filterValue <= 365),
    queryFn: () => read(api.GET(path("/broadcasts/audience"), {
      params: { query: { segment, filter_value: filterValue ?? undefined } },
    })),
  })
  return <Dialog title="زمان‌بندی پیام گروهی" onClose={close}>
    <Form cancel={close} action="ثبت زمان ارسال" onSave={async data => {
      await secure(() => read(api.POST(path("/broadcasts"), { body: {
        body: string(data, "body"), run_at: string(data, "run_at"), segment, filter_value: filterValue, key,
      } })))
      await Promise.all([cache.invalidateQueries({ queryKey: ["broadcasts"] }), cache.invalidateQueries({ queryKey: ["operations"] })])
      close()
    }}>
      <Field label="گروه گیرندگان"><Select value={segment} onChange={event => {
        const value = event.target.value as Segment
        setSegment(value); setFilter(value === "expiring" ? "7" : value === "inactive" ? "30" : "")
      }}>{Object.entries(segments).map(([value, title]) => <option value={value} key={value}>{title}</option>)}</Select></Field>
      {selection && <Field label={segment === "plan" ? "پلن" : segment === "location" ? "موقعیت" : "تعداد روز"}>
        {options ? <Select value={filter} required onChange={e => setFilter(e.target.value)}>
          <option value="">انتخاب کنید</option>{options.map(row => <option key={row.id} value={row.id}>{row.name}</option>)}
        </Select> : <Input dir="ltr" required inputMode="numeric" value={filter} onChange={e => setFilter(e.target.value)} />}
      </Field>}
      {preview.data !== undefined && <p className="notice" role="status">برآورد فعلی گیرندگان {num(preview.data)} نفر</p>}
      <ErrorNote error={preview.error} />
      <Field label="زمان ارسال به وقت تهران"><Input type="datetime-local" dir="ltr" name="run_at" required defaultValue={tehranMinute.format(new Date()).replace(" ", "T")} /></Field>
      <Field label="پیام تلگرام"><Textarea name="body" required maxLength={3500} /></Field>
    </Form>
  </Dialog>
}

function BroadcastDetails({ campaign, close, write }: { campaign: Campaign; close: () => void; write: boolean }) {
  const [filter, setFilter] = useState<DeliveryState | "">("")
  const [cancelling, setCancelling] = useState(false)
  const { offset, limit, setOffset } = usePagination()
  const cache = useQueryClient()
  const secure = useSecure()
  const params = { path: { broadcast_id: campaign.id } }
  const query = useQuery({ queryKey: ["broadcast-delivery", campaign.id, offset, filter],
    queryFn: async () => {
      const page = await read(api.GET(path("/broadcasts/{broadcast_id}/deliveries"), { params: {
        ...params, query: { offset, limit, status: filter || undefined },
      } }))
      return { ...page, items: page.items.map(item => ({ ...item, id: item.user_id })) }
    } })
  return <Dialog title={`گزارش ارسال ${num(campaign.id)}`} onClose={close}>
    <p dir="auto" className="support-message">{campaign.body}</p>
    <Details items={[["زمان", date(campaign.run_at)], ["وضعیت", <Status value={campaign.status} />],
      ...Object.entries(deliveryStates).map(([state, title]): [string, string] => [title, num(campaign.counts?.[state] ?? 0)])]} />
    <Listing query={query} onPage={setOffset}
      filters={<><Select aria-label="نتیجهٔ تحویل" value={filter} onChange={e => { setFilter(e.target.value as typeof filter); setOffset(0) }}>
        <option value="">همهٔ گیرندگان</option>{Object.entries(deliveryStates).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </Select><Button variant="secondary" onClick={() => {
        void query.refetch(); void cache.invalidateQueries({ queryKey: ["broadcasts"] })
      }}>تازه‌سازی</Button></>}
      columns={[
        { title: "کاربر", render: (row: Model<"DeliveryOut">) => num(row.user_id) },
        { title: "نتیجه", render: (row: Model<"DeliveryOut">) => deliveryStates[row.status as DeliveryState] ?? row.status },
        { title: "تلاش", render: (row: Model<"DeliveryOut">) => num(row.attempts) },
        { title: "خطا", render: (row: Model<"DeliveryOut">) => row.failure ? failures[row.failure] ?? row.failure : "—" },
      ]} />
    {write && ["scheduled", "sending"].includes(campaign.status) && (cancelling ?
      <Form danger action="لغو ارسال" cancel={() => setCancelling(false)} onSave={async () => {
        await secure(() => read(api.POST(path("/broadcasts/{broadcast_id}/cancel"), { params })))
        await cache.invalidateQueries({ queryKey: ["broadcasts"] })
        close()
      }}><p>ارسال‌های باقی‌مانده از صف خارج می‌شوند.</p></Form> :
      <div><Button variant="danger" onClick={() => setCancelling(true)}>لغو پیام‌های باقی‌مانده</Button></div>)}
  </Dialog>
}

export function Backups() {
  const write = can(useSession(), "backups.write")
  const [confirm, setConfirm] = useState(false)
  const [job, setJob] = useState<number>()
  const [key, setKey] = useState(() => crypto.randomUUID())
  const secure = useSecure()
  const cache = useQueryClient()
  const query = useQuery({ queryKey: ["backups"], queryFn: () => read(api.GET(path("/backups"))) })
  return <>
    <PageHeader title="نسخه‌های پشتیبان" description="فایل‌های رمزنگاری‌شدهٔ دیتابیس و تصاویر رسید"
      actions={<div className="toolbar">
        <Button variant="secondary" onClick={() => void query.refetch()}><RefreshCw size={17} /> تازه‌سازی</Button>
        {write && query.data?.enabled && <Button onClick={() => setConfirm(true)}><HardDrive size={18} /> ساخت بکاپ</Button>}
      </div>} />
    {job !== undefined && <p className="notice" role="status">درخواست بکاپ در صف ثبت شد. شمارهٔ کار {num(job)}</p>}
    <Section title="آرشیوها">
      <ErrorNote error={query.error} />{query.isPending && <Loading />}
      {query.data && (query.data.enabled ? <Table rows={query.data.archives.map(row => ({ ...row, id: row.name }))} columns={[
        { title: "نام فایل", render: row => <bdi>{row.name}</bdi> },
        { title: "زمان ساخت", render: row => date(row.created_at) },
        { title: "حجم", render: row => `${num(Math.round(row.size / 1024))} کیلوبایت` },
      ]} /> : <Empty>مسیر ذخیرهٔ بکاپ هنوز تنظیم نشده است.</Empty>)}
    </Section>
    {confirm && <Dialog title="ساخت نسخهٔ پشتیبان" onClose={() => setConfirm(false)}>
      <Form action="ثبت درخواست بکاپ" cancel={() => setConfirm(false)} onSave={async () => {
        const result = await secure(() => read(api.POST(path("/backups"), { body: { key } })))
        setJob(result.id)
        setConfirm(false)
        setKey(crypto.randomUUID())
        await cache.invalidateQueries({ queryKey: ["jobs"] })
      }}><p>یک نسخهٔ رمزنگاری‌شده از دیتابیس در مسیر بکاپ ذخیره می‌شود.</p></Form>
    </Dialog>}
  </>
}
