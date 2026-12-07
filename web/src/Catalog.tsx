import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import { Link } from "react-router-dom"
import { api, path, read, type Model } from "./api/client"
import { can, useSecure, useSession } from "./auth"
import { bytes, date, digits, integer, linkDelivery, money, num, optionalInteger, quotaBytes, quotaInput, rialsFromToman, string, toman, tomanInput } from "./format"
import { EditButton, Listing } from "./Lists"
import { Button, Check, Dialog, Details, ErrorNote, Field, Form, Input, LinkDeliverySelect, Loading, PageHeader, Pager, Select, Status, Textarea, usePagination } from "./ui"

type Destination = Model<"CatalogDestination">
type Inbound = Model<"InboundOut">

function inboundName(name: string | null, id: string | null, port: number | null) {
  if (id === null) return "اینباند ثبت نشده"
  const label = !name || name === id ? "اینباند" : name
  return port === null ? label : `${label} · ${port}`
}

function inboundOption(inbound: Inbound) {
  return `${inboundName(inbound.label, inbound.inbound_ref, inbound.port)} · #${inbound.inbound_ref}${inbound.enabled ? "" : " · غیرفعال"}`
}

const destinationMessages: Record<string, string> = {
  location_disabled: "موقعیت غیرفعال",
  inbound_unavailable: "اینباند در دسترس نیست",
  unsupported_protocol: "پروتکل برای فروش پشتیبانی نمی‌شود",
  subscription_required: "نشانی پایهٔ اشتراک پنل وارد نشده",
}

function DestinationLabel({ destination, showLocation = true }: { destination: Destination; showLocation?: boolean }) {
  const label = inboundName(destination.inbound_name, destination.inbound_ref, destination.port)
  return <span className="destination-label">
    {showLocation && <strong><bdi>{destination.location_name}</bdi></strong>}
    <small><bdi>{destination.panel_name}</bdi> <span aria-hidden="true">/</span> <bdi>{label}</bdi>
      {destination.inbound_ref !== null && <> <bdi dir="ltr">#{destination.inbound_ref}</bdi></>}
    </small>
    {destination.status !== "available" && <small>{destinationMessages[destination.status] ?? "برای فروش آماده نیست"}</small>}
  </span>
}

function DestinationList({ values }: { values?: Destination[] }) {
  return values?.length ? <div className="destination-list">{values.map(destination =>
    <DestinationLabel key={destination.location_id} destination={destination} />
  )}</div> : <span className="muted">مقصدی انتخاب نشده</span>
}

export function wordList(value: string) { return value.split(/[,،]/).map(word => word.trim()).filter(Boolean) }
export function visibility(data: FormData): Model<"Visibility"> {
  return { roles: wordList(string(data, "roles")), trust: integer(data.get("trust")), flags: wordList(string(data, "flags")) }
}
export function VisibilityFields({ value }: { value?: Record<string, unknown> }) {
  return <>
    <Field label="نقش‌های مجاز" hint="با ویرگول جدا کنید. خالی یعنی همهٔ نقش‌ها."><Input name="roles" defaultValue={Array.isArray(value?.roles) ? value.roles.join(", ") : ""} dir="ltr" /></Field>
    <Field label="حداقل سطح اعتماد"><Input name="trust" defaultValue={typeof value?.trust === "number" ? value.trust : 0} dir="ltr" inputMode="numeric" required /></Field>
    <Field label="قابلیت‌های لازم" hint="شناسه‌ها را با ویرگول جدا کنید."><Input name="flags" defaultValue={Array.isArray(value?.flags) ? value.flags.join(", ") : ""} dir="ltr" /></Field>
  </>
}

export function Plans() {
  const { offset, limit, setOffset } = usePagination()
  const [editor, edit] = useState<Model<"PlanOut"> | "new">()
  const session = useSession()
  const write = can(session, "catalog.write")
  const query = useQuery({ queryKey: ["plans", offset], queryFn: () => read(api.GET(path("/plans"), { params: { query: { offset, limit } } })) })
  return <>
    <PageHeader title="پلن‌ها" description="قیمت، حجم، مدت و موقعیت پلن‌های قابل خرید" actions={write && <Button onClick={() => edit("new")}>افزودن پلن</Button>} />
    <Listing query={query} onPage={setOffset} columns={[
      { title: "نام", render: row => row.name }, { title: "قیمت", render: row => toman(row.price) },
      { title: "پنل و اینباند", render: row => <DestinationList values={row.destinations} /> },
      { title: "مدت", render: row => `${num(row.duration_days)} روز` }, { title: "حجم", render: row => bytes(row.traffic_bytes) },
      { title: "وضعیت", render: row => <Status value={row.enabled ? "active" : "disabled"} /> },
      { title: "عملیات", render: row => <EditButton onClick={() => edit(row)}>{write ? "ویرایش" : "جزئیات"}</EditButton> },
    ]} />
    {editor && <PlanEditor row={editor === "new" ? undefined : editor} close={() => edit(undefined)} write={write} />}
  </>
}

function PlanEditor({ row, close, write }: { row?: Model<"PlanOut">; close: () => void; write: boolean }) {
  const cache = useQueryClient()
  const panelWrite = can(useSession(), "panels.write")
  const [disable, setDisable] = useState(false)
  const [subscription, setSubscription] = useState<Model<"LocationOut">>()
  const [selected, setSelected] = useState(() => new Set(row?.location_ids))
  const { offset, limit, setOffset } = usePagination()
  const locationList = useQuery({ queryKey: ["locations", "options", offset], enabled: write, queryFn: () => read(api.GET(path("/locations"), { params: { query: { offset, limit } } })) })
  function toggleDestination(id: number, checked: boolean) {
    setSelected(current => {
      const updated = new Set(current)
      if (checked) updated.add(id)
      else updated.delete(id)
      return updated
    })
  }
  return <><Dialog title={row ? row.name : "افزودن پلن"} onClose={close}>
    {!write && row && <Details items={[["توضیحات", row.description], ["مدت", num(row.duration_days)], ["قیمت", toman(row.price)], ["حجم", bytes(row.traffic_bytes)], ["محدودیت دستگاه", row.device_limit], ["پنل و اینباند", <DestinationList values={row.destinations} />]]} />}
    {write && (disable && row ? <Form action="غیرفعال‌کردن پلن" danger cancel={() => setDisable(false)} onSave={async () => {
      await read(api.DELETE(path("/plans/{plan_id}"), { params: { path: { plan_id: row.id } } }))
      await cache.invalidateQueries({ queryKey: ["plans"] })
      close()
    }}><p>این پلن از فهرست خرید خارج می‌شود.</p></Form> : <>
      <ErrorNote error={locationList.error} />
      <Form cancel={close} onSave={async data => {
        const body: Model<"PlanValue"> = {
          name: string(data, "name"), description: string(data, "description") || null, duration_days: integer(data.get("duration")),
          traffic_bytes: quotaBytes(data.get("traffic")), device_limit: optionalInteger(data.get("devices")), price: rialsFromToman(data.get("price")),
          sort: integer(data.get("sort")), tags: wordList(string(data, "tags")), enabled: data.has("enabled"), is_test: data.has("trial"),
          visibility: visibility(data), location_ids: [...selected],
          link_delivery: linkDelivery(data),
        }
        if (body.enabled && !selected.size) throw new Error("برای فعال‌کردن پلن یک مقصد فروش انتخاب کنید.")
        if (row) await read(api.PUT(path("/plans/{plan_id}"), { params: { path: { plan_id: row.id } }, body }))
        else await read(api.POST(path("/plans"), { body }))
        await cache.invalidateQueries({ queryKey: ["plans"] })
        close()
      }}>
        <Field label="نام پلن"><Input name="name" defaultValue={row?.name} required maxLength={120} /></Field>
        <div className="field-grid">
          <Field label="قیمت به تومان"><Input name="price" inputMode="decimal" defaultValue={tomanInput(row?.price)} dir="ltr" required /></Field>
          <Field label="مدت به روز"><Input name="duration" inputMode="numeric" defaultValue={row?.duration_days ?? 30} dir="ltr" required /></Field>
          <Field label="حجم به گیگابایت" hint="مثلاً ۰٫۵ برای ۵۱۲ مگابایت. خالی یعنی نامحدود."><Input name="traffic" inputMode="decimal" defaultValue={quotaInput(row?.traffic_bytes)} dir="ltr" placeholder="نامحدود" /></Field>
        </div>
        <LinkDeliverySelect parent="طبق تنظیمات ربات" value={row?.link_delivery} />
        <fieldset className="destination-picker"><legend>مقصدهای فروش</legend>
          {locationList.isPending && <Loading />}
          {locationList.data?.items.map(item => <div className="destination-option" key={item.id}>
            <Check checked={selected.has(item.id)}
              disabled={!selected.has(item.id) && item.destination?.status !== "available"}
              onChange={event => toggleDestination(item.id, event.target.checked)}
            >{item.destination ? <DestinationLabel destination={item.destination} /> : item.name}</Check>
            {panelWrite && item.destination?.status === "subscription_required" &&
              <Button variant="secondary" onClick={() => setSubscription(item)}>تنظیم نشانی اشتراک</Button>}
          </div>)}
          {locationList.data && <Pager {...locationList.data} onChange={setOffset} />}
          {locationList.data?.total === 0 && <p>ابتدا <Link to="/locations" onClick={close}>یک موقعیت فروش</Link> برای پنل و اینباند بسازید.</p>}
          {selected.size > 0 && <small>{num(selected.size)} مقصد انتخاب شده</small>}
        </fieldset>
        <div className="toolbar">
          <Check name="enabled" defaultChecked={row?.enabled ?? true}>فعال</Check>
          <Check name="trial" defaultChecked={row?.is_test ?? false}>پلن آزمایشی</Check>
        </div>
        <details><summary>جزئیات و نمایش در ربات</summary><div className="form">
          <Field label="توضیحات"><Textarea name="description" defaultValue={row?.description ?? ""} maxLength={4000} /></Field>
          <div className="field-grid">
            <Field label="حد دستگاه"><Input name="devices" inputMode="numeric" defaultValue={row?.device_limit ?? ""} dir="ltr" placeholder="نامحدود" /></Field>
            <Field label="ترتیب"><Input name="sort" inputMode="numeric" defaultValue={row?.sort ?? 0} dir="ltr" required /></Field>
            <Field label="برچسب‌ها"><Input name="tags" defaultValue={row?.tags.join("، ")} /></Field>
          </div>
          <VisibilityFields value={row?.visibility_json} />
        </div></details>
      </Form>
      {row?.enabled && <Button variant="danger" onClick={() => setDisable(true)}>غیرفعال‌کردن</Button>}
    </>)}
  </Dialog>
    {subscription && <Dialog title={`نشانی اشتراک · ${subscription.destination?.panel_name}`} onClose={() => setSubscription(undefined)}>
      <SubscriptionForm panelId={subscription.panel_id} cancel={() => setSubscription(undefined)} />
    </Dialog>}
  </>
}

export function Locations() {
  const { offset, limit, setOffset } = usePagination()
  const [editor, edit] = useState<Model<"LocationOut"> | "new">()
  const session = useSession()
  const write = can(session, "catalog.write")
  const query = useQuery({ queryKey: ["locations", offset], queryFn: () => read(api.GET(path("/locations"), { params: { query: { offset, limit } } })) })
  return <>
    <PageHeader title="موقعیت‌ها" description="اتصال موقعیت‌های فروش به اینباندهای ثبت‌شده" actions={write && <Button onClick={() => edit("new")}>افزودن موقعیت</Button>} />
    <Listing query={query} onPage={setOffset} columns={[
      { title: "موقعیت", render: row => <>{row.flag} {row.name}</> },
      { title: "پنل و اینباند", render: row => row.destination ? <DestinationLabel destination={row.destination} showLocation={false} /> : "—" },
      { title: "اولویت", render: row => num(row.priority) },
      { title: "وضعیت", render: row => <Status value={row.enabled ? "active" : "disabled"} /> },
      ...(write ? [{ title: "عملیات", render: (row: Model<"LocationOut">) => <EditButton onClick={() => edit(row)}>ویرایش</EditButton> }] : []),
    ]} />
    {editor && <LocationEditor row={editor === "new" ? undefined : editor} close={() => edit(undefined)} />}
  </>
}

function LocationEditor({ row, close }: { row?: Model<"LocationOut">; close: () => void }) {
  const session = useSession()
  const panelAccess = can(session, "panels.read", "panels.write")
  const [panel, setPanel] = useState(row?.panel_id ?? 0)
  const [disable, setDisable] = useState(false)
  const cache = useQueryClient()
  const panels = useQuery({ queryKey: ["panels", "options"], enabled: panelAccess, queryFn: () => read(api.GET(path("/panels"), { params: { query: { limit: 100 } } })) })
  const inbounds = useQuery({ queryKey: ["inbounds", panel, "options"], enabled: panelAccess && panel > 0, queryFn: () => read(api.GET(path("/panels/{panel_id}/inbounds"), { params: { path: { panel_id: panel }, query: { limit: 100 } } })) })
  return <Dialog title={row ? row.name : "افزودن موقعیت"} onClose={close}>
    {disable && row ? <Form danger action="غیرفعال‌کردن موقعیت" cancel={() => setDisable(false)} onSave={async () => {
      await read(api.DELETE(path("/locations/{location_id}"), { params: { path: { location_id: row.id } } }))
      await Promise.all([cache.invalidateQueries({ queryKey: ["locations"] }), cache.invalidateQueries({ queryKey: ["plans"] })])
      close()
    }}><p>این موقعیت از گزینه‌های فروش خارج می‌شود.</p></Form> : <>
      <ErrorNote error={panels.error ?? inbounds.error} />
      <Form cancel={close} onSave={async data => {
        const body = { name: string(data, "name"), flag: string(data, "flag") || null, panel_id: panelAccess ? panel : integer(data.get("panel")),
          panel_inbound_id: integer(data.get("inbound")), priority: integer(data.get("priority")), enabled: data.has("enabled") }
        if (row) await read(api.PUT(path("/locations/{location_id}"), { params: { path: { location_id: row.id } }, body }))
        else await read(api.POST(path("/locations"), { body }))
        await Promise.all([cache.invalidateQueries({ queryKey: ["locations"] }), cache.invalidateQueries({ queryKey: ["plans"] })])
        close()
      }}>
        <Field label="نام موقعیت"><Input name="name" defaultValue={row?.name} required /></Field>
        <Field label="پرچم یا آیکون"><Input name="flag" defaultValue={row?.flag ?? ""} maxLength={32} /></Field>
        {panelAccess ? <>
          <Field label="پنل اتصال"><Select required value={panel || ""} onChange={event => setPanel(Number(event.target.value))}>
            <option value="">انتخاب کنید</option>
            {row && !panels.data?.items.some(item => item.id === row.panel_id) && <option value={row.panel_id}>{row.destination?.panel_name ?? "پنل فعلی"}</option>}
            {panels.data?.items.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
          </Select></Field>
          <Field label="اینباند"><Select key={panel} name="inbound" defaultValue={panel === row?.panel_id ? row.panel_inbound_id ?? "" : ""} required>
            <option value="">انتخاب کنید</option>
            {row?.panel_id === panel && row.panel_inbound_id && !inbounds.data?.items.some(item => item.id === row.panel_inbound_id) && <option value={row.panel_inbound_id}>
              {row.destination ? `${inboundName(row.destination.inbound_name, row.destination.inbound_ref, row.destination.port)} · #${row.destination.inbound_ref ?? "—"}` : "اینباند فعلی"}
            </option>}
            {inbounds.data?.items.map(item => <option key={item.id} value={item.id} disabled={!item.enabled && item.id !== row?.panel_inbound_id}>{inboundOption(item)}</option>)}
          </Select></Field>
        </> : <>
          <Field label="شناسهٔ پنل"><Input name="panel" defaultValue={row?.panel_id} dir="ltr" inputMode="numeric" required /></Field>
          <Field label="شناسهٔ نگاشت اینباند" hint="برای انتخاب بر اساس نام و پورت، دسترسی مشاهدهٔ پنل لازم است."><Input name="inbound" defaultValue={row?.panel_inbound_id ?? ""} dir="ltr" inputMode="numeric" required /></Field>
        </>}
        <Field label="اولویت"><Input name="priority" defaultValue={row?.priority ?? 0} dir="ltr" inputMode="numeric" required /></Field>
        <Check name="enabled" defaultChecked={row?.enabled ?? true}>فعال</Check>
      </Form>
      {row?.enabled && <Button variant="danger" onClick={() => setDisable(true)}>غیرفعال‌کردن</Button>}
    </>}
  </Dialog>
}

export function Panels() {
  const { offset, limit, setOffset } = usePagination()
  const [editor, edit] = useState<Model<"PanelOut"> | "new">()
  const cache = useQueryClient()
  const secure = useSecure()
  const write = can(useSession(), "panels.write")
  const query = useQuery({ queryKey: ["panels", offset], queryFn: () => read(api.GET(path("/panels"), { params: { query: { offset, limit } } })) })
  const close = () => edit(undefined)
  return <>
    <PageHeader title="پنل‌های اتصال" description="پنل‌های 3x-ui، سلامت اتصال و اینباندهای ثبت‌شده" actions={write && <Button onClick={() => edit("new")}>افزودن پنل</Button>} />
    <Listing query={query} onPage={setOffset} columns={[
      { title: "نام", render: row => row.name }, { title: "نسخه", render: row => row.version ?? "—" },
      { title: "وضعیت", render: row => <Status value={row.status} /> }, { title: "نوع استفاده", render: row => row.is_staging ? "آزمایشی" : "عملیاتی" },
      { title: "آخرین بررسی", render: row => date(row.scanned_at) }, { title: "عملیات", render: row => <EditButton onClick={() => edit(row)} /> },
    ]} />
    {editor === "new" && <Dialog title="افزودن پنل 3x-ui" onClose={close}>
      <Form cancel={close} onSave={async data => {
        await secure(() => read(api.POST(path("/panels"), { body: {
          name: string(data, "name"), base_url: string(data, "base"),
          username: string(data, "username") || null, password: String(data.get("password") ?? "") || null,
          session_cookie: string(data, "cookie") || null, totp_secret: string(data, "totp") || null,
          subscription_base_url: string(data, "subscription") || null, proxy_url: string(data, "proxy") || null, is_staging: data.has("staging"),
        } })))
        await cache.invalidateQueries({ queryKey: ["panels"] })
        close()
      }}>
        <Field label="نام پنل"><Input name="name" required /></Field>
        <Field label="نشانی پایهٔ پنل" hint="نشانی HTTPS را تا انتهای مسیر اختصاصی پنل وارد کنید. بخش /panel/ و هرچه بعد از آن است را بردارید.">
          <Input type="url" name="base" placeholder="https://panel.example.com/private-path/" dir="ltr" required />
        </Field>
        <Field label="نام کاربری پنل"><Input name="username" autoComplete="off" dir="ltr" /></Field>
        <Field label="رمز عبور پنل"><Input name="password" type="password" autoComplete="new-password" dir="ltr" /></Field>
        <Field label="مقدار کوکی نشست" hint="اگر با نام کاربری و رمز عبور وارد می‌شوید، این فیلد را خالی بگذارید.">
          <Input name="cookie" type="password" autoComplete="off" dir="ltr" />
        </Field>
        <details><summary>تنظیمات اتصال</summary><div className="form">
          <Field label="کلید راه‌اندازی رمزساز پنل" hint="در صورت فعال‌بودن رمزساز، کلید اولیهٔ آن را وارد کنید.">
            <Input name="totp" type="password" autoComplete="off" dir="ltr" />
          </Field>
          <Field label="نشانی پایهٔ اشتراک" hint="برای پیدا کردن اشتراک با لینک، بخش مشترک لینک‌ها را تا قبل از شناسهٔ آخر وارد کنید.">
            <Input name="subscription" type="url" placeholder="https://subscriptions.example.com/sub/" dir="ltr" />
          </Field>
          <Field label="نشانی پروکسی"><Input name="proxy" type="url" dir="ltr" /></Field>
          <Check name="staging">پنل آزمایشی</Check>
        </div></details>
      </Form>
    </Dialog>}
    {editor && editor !== "new" && <PanelDetails panel={editor} write={write} close={close} />}
  </>
}
function SubscriptionForm({ panelId, cancel }: { panelId: number; cancel: () => void }) {
  const cache = useQueryClient()
  const secure = useSecure()
  return <Form action="ذخیرهٔ نشانی اشتراک" cancel={cancel} onSave={async data => {
    await secure(() => read(api.PATCH(path("/panels/{panel_id}/subscription"), {
      params: { path: { panel_id: panelId } }, body: { subscription_base_url: string(data, "subscription") },
    })))
    await Promise.all([cache.invalidateQueries({ queryKey: ["panels"] }), cache.invalidateQueries({ queryKey: ["locations"] }), cache.invalidateQueries({ queryKey: ["plans"] })])
    cancel()
  }}>
    <p>این نشانی برای ساخت و تحویل لینک اشتراک به مشتری استفاده می‌شود. آن را از لینک اشتراک یکی از کاربران همین پنل بردارید.</p>
    <Field label="نشانی پایهٔ اشتراک" hint={<>اگر لینک کامل <bdi dir="ltr">https://sub.example.com/sub/abc123</bdi> است، نشانی پایه <bdi dir="ltr">https://sub.example.com/sub/</bdi> است.</>}>
      <Input type="url" name="subscription" placeholder="https://sub.example.com/sub/" dir="ltr" required />
    </Field>
  </Form>
}

function PanelDetails({ panel, write, close }: { panel: Model<"PanelOut">; write: boolean; close: () => void }) {
  const panel_id = panel.id
  const params = { path: { panel_id } }
  const [mode, setMode] = useState<"resync" | "delete" | "subscription">()
  const { offset, limit, setOffset } = usePagination()
  const cache = useQueryClient()
  const secure = useSecure()
  const detail = useQuery({ queryKey: ["panels", panel_id], queryFn: () => read(api.GET(path("/panels/{panel_id}"), { params })) })
  const health = useQuery({ queryKey: ["panels", panel_id, "health"], enabled: false, queryFn: () => read(api.GET(path("/panels/{panel_id}/health"), { params })) })
  const inbounds = useQuery({ queryKey: ["inbounds", panel_id, offset], queryFn: () => read(api.GET(path("/panels/{panel_id}/inbounds"), { params: { ...params, query: { offset, limit } } })) })
  const row = detail.data ?? panel
  const subscriptionConfigured = row.capabilities_json.includes("sub_url")
  return <Dialog title={row.name} onClose={close}>
    <Details items={[["وضعیت", <Status value={row.status} />], ["نسخه", row.version], ["آخرین همگام‌سازی", date(row.scanned_at)],
      ["نشانی پایهٔ اشتراک", subscriptionConfigured ? "ثبت شده" : row.scanned_at ? "برای فروش وارد کنید" : "پس از همگام‌سازی مشخص می‌شود"]]} />
    <ErrorNote error={health.error ?? detail.error} />
    {health.data && <p role="status">نتیجهٔ بررسی اتصال <Status value={health.data.healthy ? "healthy" : health.data.state} /></p>}
    <div className="toolbar">
      <Button variant="secondary" disabled={health.isFetching} onClick={() => void health.refetch()}>{health.isFetching ? "در حال بررسی…" : "بررسی اتصال"}</Button>
      {write && !mode && <><Button onClick={() => setMode("resync")}>همگام‌سازی اینباندها</Button>
        {row.type === "xui" && <Button variant="secondary" onClick={() => setMode("subscription")}>تنظیم نشانی اشتراک</Button>}
        <Button variant="danger" onClick={() => setMode("delete")}>حذف پنل</Button></>}
    </div>
    <Listing query={inbounds} onPage={setOffset} columns={[
      { title: "نام و پورت", render: value => <bdi>{inboundName(value.label, value.inbound_ref, value.port)}</bdi> },
      { title: "شماره در ثنایی", render: value => <bdi dir="ltr">{value.inbound_ref}</bdi> },
      { title: "وضعیت", render: value => <Status value={value.enabled ? "active" : "disabled"} /> },
    ]} />
    {write && inbounds.data?.items.some(item => item.enabled && item.port === null) && <p className="muted">برای دریافت نام و پورت اینباندهای قدیمی، دوباره همگام‌سازی کنید.</p>}
    {mode === "subscription" && <SubscriptionForm panelId={panel_id} cancel={() => setMode(undefined)} />}
    {mode && mode !== "subscription" && <Form danger={mode === "delete"} action={mode === "delete" ? "تأیید حذف پنل" : "تأیید همگام‌سازی"} cancel={() => setMode(undefined)} onSave={async () => {
      if (mode === "delete") await secure(() => read(api.DELETE(path("/panels/{panel_id}"), { params })))
      else await read(api.POST(path("/panels/{panel_id}/resync"), { params }))
      await Promise.all([cache.invalidateQueries({ queryKey: ["panels"] }), cache.invalidateQueries({ queryKey: ["inbounds", panel_id] }),
        cache.invalidateQueries({ queryKey: ["locations"] }), cache.invalidateQueries({ queryKey: ["plans"] })])
      if (mode === "delete") close()
      else setMode(undefined)
    }}><p>{mode === "delete" ? "حذف پنل از فهرست اتصال را تأیید کنید." : "فهرست اینباندهای میر‌انا با پنل تطبیق داده می‌شود."}</p></Form>}
  </Dialog>
}

export function Cards() {
  const { offset, limit, setOffset } = usePagination()
  const [editor, edit] = useState<Model<"CardOut"> | "new">()
  const [disable, setDisable] = useState(false)
  const cache = useQueryClient()
  const secure = useSecure()
  const write = can(useSession(), "cards.write")
  const query = useQuery({ queryKey: ["cards", offset], queryFn: () => read(api.GET(path("/cards"), { params: { query: { offset, limit } } })) })
  const close = () => { edit(undefined); setDisable(false) }
  const card = editor && editor !== "new" ? editor : undefined
  return <>
    <PageHeader title="کارت‌های بانکی" description="مقصدهای کارت‌به‌کارت، اولویت و سقف روزانه" actions={write && <Button onClick={() => edit("new")}>افزودن کارت</Button>} />
    <Listing query={query} onPage={setOffset} columns={[
      { title: "عنوان", render: row => row.label }, { title: "بانک", render: row => row.bank }, { title: "دارنده", render: row => row.holder },
      { title: "شماره کارت", render: row => <bdi>{row.number ? row.number.match(/.{4}/g)?.join(" ") : `•••• ${row.last4}`}</bdi> }, { title: "سقف روزانه", render: row => row.daily_limit === null ? "نامحدود" : money(row.daily_limit) },
      { title: "وضعیت", render: row => <Status value={row.active ? "active" : "disabled"} /> },
      ...(write ? [{ title: "عملیات", render: (row: Model<"CardOut">) => <EditButton onClick={() => edit(row)}>ویرایش</EditButton> }] : []),
    ]} />
    {editor && <Dialog title={card ? card.label : "افزودن کارت بانکی"} onClose={close}>
      {disable && card ? <Form danger action="غیرفعال‌کردن کارت" cancel={() => setDisable(false)} onSave={async () => {
        await secure(() => read(api.DELETE(path("/cards/{card_id}"), { params: { path: { card_id: card.id } } })))
        await cache.invalidateQueries({ queryKey: ["cards"] })
        close()
      }}><p>این کارت برای پرداخت‌های جدید انتخاب نمی‌شود.</p></Form> : <>
        <Form cancel={close} onSave={async data => {
          const limits = { daily_limit: optionalInteger(data.get("limit")), priority: integer(data.get("priority")) }
          if (card) await secure(() => read(api.PATCH(path("/cards/{card_id}"), {
            params: { path: { card_id: card.id } }, body: { ...limits, active: data.has("active") },
          })))
          else {
            const number = digits(string(data, "number")).replace(/[\s-]/g, "")
            if (!/^\d{16}$/.test(number)) throw new Error("شمارهٔ کارت باید ۱۶ رقم باشد.")
            await secure(() => read(api.POST(path("/cards"), { body: { ...limits, number, label: string(data, "label"), holder: string(data, "holder"), bank: string(data, "bank") } })))
          }
          await cache.invalidateQueries({ queryKey: ["cards"] })
          close()
        }}>
          {!card && <>
            <Field label="عنوان کارت"><Input name="label" required /></Field><Field label="بانک"><Input name="bank" required /></Field>
            <Field label="نام دارنده"><Input name="holder" required /></Field>
            <Field label="شمارهٔ کارت"><Input name="number" autoComplete="off" inputMode="numeric" dir="ltr" spellCheck={false} required /></Field>
          </>}
          {card?.number && <Field label="شمارهٔ کارت"><Input value={card.number.match(/.{4}/g)?.join(" ") ?? card.number} dir="ltr" readOnly /></Field>}
          <Field label="سقف روزانه به ریال"><Input name="limit" defaultValue={card?.daily_limit ?? ""} placeholder="نامحدود" dir="ltr" inputMode="numeric" /></Field>
          <Field label="اولویت"><Input name="priority" defaultValue={card?.priority ?? 0} dir="ltr" inputMode="numeric" required /></Field>
          {card && <Check name="active" defaultChecked={card.active}>فعال</Check>}
        </Form>
        {card?.active && <Button variant="danger" onClick={() => setDisable(true)}>غیرفعال‌کردن</Button>}
      </>}
    </Dialog>}
  </>
}
