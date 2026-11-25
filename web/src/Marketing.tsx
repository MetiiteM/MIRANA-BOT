import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import { api, path, read, type Model } from "./api/client"
import { can, useSecure, useSession } from "./auth"
import { date, integer, money, num, optionalInteger, string } from "./format"
import { Listing } from "./Lists"
import { Button, Check, Details, Dialog, ErrorNote, Field, Form, Input, Loading, PageHeader, Section, Select, Status, Table, usePagination } from "./ui"

type Coupon = Model<"DiscountOut">
type Campaign = Model<"JoinCampaign">

function localDate(instant?: string | null) {
  if (!instant) return ""
  const value = new Date(instant)
  return new Date(value.getTime() - value.getTimezoneOffset() * 60_000).toISOString().slice(0, 16)
}

function DiscountEditor({ coupon, close }: { coupon?: Coupon; close: () => void }) {
  const cache = useQueryClient()
  const secure = useSecure()
  const session = useSession()
  const scoped = session.role === "operator"
  const [kind, setKind] = useState(coupon?.kind ?? "percent")
  const plans = useQuery({
    queryKey: ["marketing-plans"], enabled: can(session, "catalog.read", "catalog.write"),
    queryFn: () => read(api.GET(path("/plans"), { params: { query: { limit: 100 } } })),
  })
  return <Dialog title={coupon ? "ویرایش کد تخفیف" : "ساخت کد تخفیف"} onClose={close}>
    <Form cancel={close} onSave={async data => {
      const expiry = string(data, "expires")
      const body: Model<"DiscountValue"> = {
        code: string(data, "code"), kind, value: integer(data.get("value")),
        plan_id: optionalInteger(data.get("plan")), usage_limit: optionalInteger(data.get("total")),
        per_user: integer(data.get("per_user")), enabled: data.has("enabled"),
        welcome_only: !scoped && data.has("welcome"),
        expires_at: expiry ? new Date(expiry).toISOString() : null,
      }
      await secure(() => coupon
        ? read(api.PUT(path("/discounts/{coupon_id}"), { params: { path: { coupon_id: coupon.id } }, body }))
        : read(api.POST(path("/discounts"), { body })))
      await cache.invalidateQueries({ queryKey: ["discounts"] })
      close()
    }}>
      <div className="field-grid">
        <Field label="کد"><Input name="code" dir="ltr" required maxLength={40} pattern="[A-Za-z0-9_\-]+" defaultValue={coupon?.code} readOnly={!!coupon} /></Field>
        <Field label="نوع تخفیف"><Select value={kind} onChange={event => setKind(event.target.value as Coupon["kind"])}><option value="percent">درصدی</option><option value="fixed">مبلغ ثابت</option></Select></Field>
        <Field label={kind === "percent" ? "درصد تخفیف" : "مبلغ تخفیف به ریال"}><Input name="value" dir="ltr" inputMode="numeric" required defaultValue={coupon?.value} /></Field>
        <Field label="پلن">
          {plans.data && plans.data.total <= 100 ? <Select name="plan" defaultValue={coupon?.plan_id ?? ""}><option value="">همهٔ پلن‌ها</option>{plans.data.items.map(plan => <option value={plan.id} key={plan.id}>{plan.name}</option>)}</Select> :
            <Input name="plan" dir="ltr" inputMode="numeric" defaultValue={coupon?.plan_id ?? ""} placeholder="شناسهٔ پلن، اختیاری" />}
        </Field>
        <Field label="سقف کل استفاده"><Input name="total" dir="ltr" inputMode="numeric" defaultValue={coupon?.usage_limit ?? ""} /></Field>
        <Field label="سقف استفاده برای هر کاربر"><Input name="per_user" dir="ltr" required inputMode="numeric" defaultValue={coupon?.per_user ?? 1} /></Field>
        <Field label="انقضا به وقت مرورگر"><Input name="expires" dir="ltr" type="datetime-local" defaultValue={localDate(coupon?.expires_at)} /></Field>
      </div>
      <Check name="enabled" defaultChecked={coupon?.enabled ?? true}>فعال</Check>
      {!scoped && <Check name="welcome" defaultChecked={coupon?.welcome_only ?? false}>ویژهٔ اولین خرید</Check>}
    </Form>
  </Dialog>
}

function PolicyEditor({ value, close }: { value: Model<"Policy">; close: () => void }) {
  const [campaigns, setCampaigns] = useState<Campaign[]>(value.campaigns ?? [])
  const [kind, setKind] = useState(value.referrals.kind ?? "off")
  const cache = useQueryClient()
  const secure = useSecure()
  return <Dialog title="پیشنهاد خوشامد، معرفی و عضویت" onClose={close}>
    <Form cancel={close} onSave={async data => {
      const body: Model<"Policy"> = {
        welcome_code: string(data, "welcome"),
        referrals: {
          kind, wallet_rial: optionalInteger(data.get("wallet")) ?? value.referrals.wallet_rial,
          days: optionalInteger(data.get("days")) ?? value.referrals.days,
          minimum_rial: integer(data.get("minimum")), max_rewards: integer(data.get("maximum")),
        },
        campaigns: campaigns.map(item => ({
          channel: item.channel.trim(), starts_at: new Date(item.starts_at).toISOString(),
          ends_at: new Date(item.ends_at).toISOString(),
        })),
      }
      await secure(() => read(api.PUT(path("/marketing/policy"), { body })))
      await cache.invalidateQueries({ queryKey: ["marketing-policy"] })
      await cache.invalidateQueries({ queryKey: ["menus"] })
      close()
    }}>
      <div className="field-grid">
        <Field label="کد خودکار اولین خرید"><Input name="welcome" dir="ltr" maxLength={40} defaultValue={value.welcome_code} /></Field>
        <Field label="پاداش معرفی"><Select value={kind} onChange={event => setKind(event.target.value as typeof kind)}><option value="off">غیرفعال</option><option value="wallet">اعتبار کیف پول</option><option value="days">روز هدیه</option></Select></Field>
        {kind === "wallet" && <Field label="اعتبار پاداش به ریال"><Input name="wallet" required inputMode="numeric" defaultValue={value.referrals.wallet_rial} /></Field>}
        {kind === "days" && <Field label="تعداد روز هدیه"><Input name="days" required inputMode="numeric" defaultValue={value.referrals.days} /></Field>}
        <Field label="حداقل مبلغ خرید واجد شرایط به ریال"><Input name="minimum" required inputMode="numeric" defaultValue={value.referrals.minimum_rial} /></Field>
        <Field label="حداکثر پاداش هر معرف"><Input name="maximum" required inputMode="numeric" defaultValue={value.referrals.max_rewards} /></Field>
      </div>
      <h3>کمپین‌های عضویت اجباری</h3>
      {campaigns.map((item, index) => <fieldset key={index} className="topic-route">
        <legend>کانال {num(index + 1)}</legend>
        <Field label="نام کاربری یا شناسهٔ کانال"><Input dir="ltr" required value={item.channel} onChange={event => setCampaigns(previous => previous.map((entry, i) => i === index ? { ...entry, channel: event.target.value } : entry))} /></Field>
        <div className="field-grid">
          {(["starts_at", "ends_at"] as const).map((key, position) => <Field key={key} label={position ? "پایان به وقت مرورگر" : "آغاز به وقت مرورگر"}>
            <Input dir="ltr" type="datetime-local" required value={item[key]} onChange={event => setCampaigns(previous => previous.map((entry, i) => i === index ? { ...entry, [key]: event.target.value } : entry))} />
          </Field>)}
        </div>
        <Button variant="ghost" onClick={() => setCampaigns(previous => previous.filter((_, i) => i !== index))}>برداشتن کانال</Button>
      </fieldset>)}
      {campaigns.length < 10 && <Button variant="secondary" onClick={() => setCampaigns(previous => [...previous, { channel: "", starts_at: "", ends_at: "" }])}>افزودن کانال</Button>}
    </Form>
  </Dialog>
}

export function Marketing() {
  const session = useSession()
  const global = can(session, "marketing.read")
  const writes = can(session, "marketing.write", "operator.scoped")
  const [edit, setEdit] = useState<Coupon | "new">()
  const [policyOpen, setPolicyOpen] = useState(false)
  const pagination = usePagination()
  const discounts = useQuery({
    queryKey: ["discounts", pagination.offset],
    queryFn: () => read(api.GET(path("/discounts"), { params: { query: { offset: pagination.offset, limit: pagination.limit } } })),
  })
  const policy = useQuery({ queryKey: ["marketing-policy"], enabled: global, queryFn: () => read(api.GET(path("/marketing/policy"))) })
  const rewards = usePagination()
  const referrals = useQuery({
    queryKey: ["referral-rewards", rewards.offset], enabled: global,
    queryFn: () => read(api.GET(path("/referrals"), { params: { query: { offset: rewards.offset, limit: rewards.limit } } })),
    select: data => ({ ...data, items: data.items.map(item => ({ ...item, id: item.referred_id })) }),
  })
  return <>
    <PageHeader title={global ? "بازاریابی" : "کدهای تخفیف من"} description={global ? "تخفیف، معرفی دوستان و کمپین عضویت" : "تخفیف برای کاربران واگذارشده"} />
    {global && <Section title="کمپین‌ها و معرفی دوستان" actions={can(session, "marketing.write") && policy.data && <Button onClick={() => setPolicyOpen(true)}>تنظیمات کمپین</Button>}>
      <ErrorNote error={policy.error} />{policy.isPending ? <Loading /> : policy.data && <div className="marketing-summary">
        <Details items={[
          ["پاداش معرفی", policy.data.referrals.kind === "wallet" ? "اعتبار کیف پول" : policy.data.referrals.kind === "days" ? "روز هدیه" : "غیرفعال"],
          ["کد خودکار اولین خرید", <bdi>{policy.data.welcome_code || "تنظیم نشده"}</bdi>],
          ["کمپین عضویت", num(policy.data.campaigns?.length ?? 0)],
        ]} />
      </div>}
    </Section>}
    <Section title="کدهای تخفیف" actions={writes && <Button onClick={() => setEdit("new")}>کد جدید</Button>}>
      <Listing query={discounts} onPage={pagination.setOffset} columns={[
        { title: "کد", render: row => <div className="discount-label">
          <bdi>{row.code}</bdi>
          <span><Status value={row.enabled ? "active" : "disabled"} />{row.expires_at && <small>{date(row.expires_at)}</small>}</span>
        </div> },
        { title: "تخفیف", render: row => row.kind === "percent" ? `${num(row.value)}٪` : money(row.value) },
        ...(writes ? [{ title: "عملیات", render: (row: Coupon) => <Button variant="secondary" onClick={() => setEdit(row)}>ویرایش</Button> }] : []),
      ]} />
    </Section>
    {global && <Section title="پاداش‌های ثبت‌شدهٔ معرفی">
      <Listing query={referrals} onPage={rewards.setOffset} columns={[
        { title: "معرف", render: row => num(row.referrer_id) }, { title: "سفارش", render: row => num(row.purchase_id) },
        { title: "پاداش", render: row => row.kind === "wallet" ? money(row.value) : `${num(row.value)} روز` },
        { title: "زمان", render: row => date(row.created_at) },
      ]} />
    </Section>}
    {edit && <DiscountEditor coupon={edit === "new" ? undefined : edit} close={() => setEdit(undefined)} />}
    {policyOpen && policy.data && <PolicyEditor value={{
      ...policy.data,
      campaigns: policy.data.campaigns?.map(item => ({ ...item, starts_at: localDate(item.starts_at), ends_at: localDate(item.ends_at) })),
    }} close={() => setPolicyOpen(false)} />}
  </>
}

export function OperatorArea() {
  const users = usePagination()
  const activity = usePagination()
  const customers = useQuery({ queryKey: ["operator-users", users.offset], queryFn: () => read(api.GET(path("/operator/users"), { params: { query: { offset: users.offset, limit: users.limit } } })) })
  const events = useQuery({ queryKey: ["operator-activity", activity.offset], queryFn: () => read(api.GET(path("/operator/activity"), { params: { query: { offset: activity.offset, limit: activity.limit } } })) })
  return <>
    <PageHeader title="محدودهٔ اپراتور" description="کاربران واگذارشده و تغییرات کدهای تخفیف خودت" />
    <Section title="کاربران واگذارشده"><Listing query={customers} onPage={users.setOffset} columns={[
      { title: "کاربر", render: row => row.name || num(row.id) }, { title: "وضعیت", render: row => <Status value={row.status} /> },
    ]} /></Section>
    <Section title="فعالیت کدهای تخفیف"><Listing query={events} onPage={activity.setOffset} columns={[
      { title: "عملیات", render: () => "ثبت یا ویرایش کد تخفیف" }, { title: "زمان", render: row => date(row.at) },
    ]} /></Section>
  </>
}

export function Operators() {
  const query = useQuery({ queryKey: ["operators"], queryFn: () => read(api.GET(path("/operators"))) })
  const [target, setTarget] = useState<Model<"OperatorOut">>()
  const [assigned, setAssigned] = useState(false)
  const write = can(useSession(), "admins.write")
  const cache = useQueryClient()
  const secure = useSecure()
  return <>
    <PageHeader title="اپراتورها" description="حساب اپراتور را از بخش مدیران با نقش Operator بسازید." />
    <Section title="محدودیت قیمت"><ErrorNote error={query.error} />{query.isPending && <Loading />}
      {query.data && <Table rows={query.data} columns={[
        { title: "اپراتور", render: row => <bdi>{row.username}</bdi> },
        { title: "محدودیت‌ها", render: row => <div className="discount-label">
          {row.max_discount_rial != null && <small>سقف هر تخفیف {money(row.max_discount_rial)}</small>}
          {row.min_price_rial != null && <small>کف قیمت نهایی {money(row.min_price_rial)}</small>}
          {row.budget_rial != null && <small>بودجهٔ کل {money(row.budget_rial)}</small>}
          {row.max_discount_rial == null && row.min_price_rial == null && row.budget_rial == null && "—"}
        </div> },
        ...(write ? [{ title: "عملیات", render: (row: Model<"OperatorOut">) => <Button variant="secondary" onClick={() => setTarget(row)}>ویرایش</Button> }] : []),
      ]} />}
    </Section>
    {write && query.data && query.data.length > 0 && <Section title="واگذاری کاربر">
      <Form action="ثبت واگذاری" onSave={async data => {
        await secure(() => read(api.PUT(path("/operators/assignment/{user_id}"), {
          params: { path: { user_id: integer(data.get("user")) } },
          body: { operator_id: optionalInteger(data.get("operator")) },
        })))
        setAssigned(true)
      }}>
        <div className="field-grid">
          <Field label="شناسهٔ کاربر در پنل"><Input required name="user" dir="ltr" inputMode="numeric" onChange={() => setAssigned(false)} /></Field>
          <Field label="اپراتور"><Select name="operator" onChange={() => setAssigned(false)}><option value="">برداشتن واگذاری</option>{query.data.map(row => <option key={row.id} value={row.id}>{row.username}</option>)}</Select></Field>
        </div>
        {assigned && <p role="status">واگذاری ذخیره شد.</p>}
      </Form>
    </Section>}
    {target && <Dialog title={`محدودیت قیمت ${target.username}`} onClose={() => setTarget(undefined)}>
      <Form cancel={() => setTarget(undefined)} onSave={async data => {
        await secure(() => read(api.PUT(path("/operators/{admin_id}/limits"), {
          params: { path: { admin_id: target.id } },
          body: { max_discount_rial: optionalInteger(data.get("max")), min_price_rial: optionalInteger(data.get("min")), budget_rial: optionalInteger(data.get("budget")) },
        })))
        await cache.invalidateQueries({ queryKey: ["operators"] })
        setTarget(undefined)
      }}>
        <Field label="حداکثر تخفیف هر سفارش به ریال"><Input name="max" dir="ltr" inputMode="numeric" defaultValue={target.max_discount_rial ?? ""} /></Field>
        <Field label="حداقل قیمت نهایی به ریال"><Input name="min" dir="ltr" inputMode="numeric" defaultValue={target.min_price_rial ?? ""} /></Field>
        <Field label="بودجهٔ کل تخفیف به ریال"><Input name="budget" dir="ltr" inputMode="numeric" defaultValue={target.budget_rial ?? ""} /></Field>
      </Form>
    </Dialog>}
  </>
}
