import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import { api, path, read, selectedBot, type Model } from "./api/client"
import { date, digits, num, string } from "./format"
import { useWording } from "./preferences"
import { Button, Details, Dialog, ErrorNote, Field, Form, Input, Loading, PageHeader, Section, Select, Table } from "./ui"

type Storefront = Model<"StorefrontOut">
const registryKey = ["storefronts"] as const
const list = () => read(api.GET(path("/storefronts")))

function ownerId(data: FormData) {
  const value = digits(string(data, "owner"))
  if (!value) return null
  const id = Number(value)
  if (!/^\d+$/.test(value) || !Number.isSafeInteger(id) || id <= 0 || id >= 2 ** 52) {
    throw new Error("شناسهٔ عددی تلگرام مالک را بررسی کنید.")
  }
  return id
}

function OwnerInput({ value }: { value?: number | null }) {
  const word = useWording()
  return <Field label={word("شناسهٔ تلگرام مالک", "Owner Telegram ID")}
    hint={word("خالی یعنی مالک اصلی میرانا. مالک در پیوی ربات /admin را می‌فرستد.", "Leave blank to use the installation owner. The owner sends /admin in private chat.")}>
    <Input name="owner" dir="ltr" inputMode="numeric" defaultValue={value ?? ""} maxLength={16} />
  </Field>
}

export function openBot(id?: number) {
  const target = new URL(window.location.href)
  if (id !== undefined) target.searchParams.set("bot", String(id))
  else target.searchParams.delete("bot")
  target.hash = "/"
  window.location.assign(target)
}

export function BotSelector() {
  const word = useWording()
  const registry = useQuery({ queryKey: registryKey, queryFn: list })
  if (!selectedBot && !registry.data?.length) return null
  return <Select className="bot-selector" aria-label={word("انتخاب ربات", "Select bot")}
    value={selectedBot ?? ""} onChange={event => openBot(event.target.value ? Number(event.target.value) : undefined)}>
    <option value="">{word("ربات اصلی", "Main bot")}</option>
    {selectedBot && !registry.data?.some(row => String(row.bot_id) === selectedBot) &&
      <option value={selectedBot}>{word("ربات انتخاب‌شده", "Selected bot")}</option>}
    {registry.data?.map(row => <option key={row.bot_id} value={row.bot_id}>{row.label}</option>)}
  </Select>
}

export function Storefronts() {
  const word = useWording()
  const queries = useQueryClient()
  const registry = useQuery({ queryKey: registryKey, queryFn: list })
  const [creating, setCreating] = useState(false)
  const [changing, setChanging] = useState<Storefront>()
  const [editing, setEditing] = useState<Storefront>()
  const [showHealth, setShowHealth] = useState(false)
  const refresh = () => queries.invalidateQueries({ queryKey: registryKey })

  return <>
    <PageHeader title={word("ربات‌های فروش", "Sales bots")}
      description={word("هر ربات توکن، پلن‌ها و مشتریان خودش را دارد.", "Each bot has its own token, plans and customers.")}
      actions={<>
        <Button variant="secondary" onClick={() => setShowHealth(true)}>{word("سلامت ربات‌ها", "Bot health")}</Button>
        <Button onClick={() => setCreating(true)}>{word("افزودن ربات", "Add bot")}</Button>
      </>} />
    {showHealth && <StorefrontHealth onClose={() => setShowHealth(false)} />}
    <Section>
      <ErrorNote error={registry.error} />
      {registry.isPending ? <Loading /> : <Table rows={(registry.data ?? []).map(row => ({ ...row, id: row.bot_id }))} columns={[
        { title: word("نام", "Name"), render: row => <bdi>{row.label}</bdi> },
        { title: word("نام کاربری تلگرام", "Telegram username"), render: row => <bdi>@{row.username}</bdi> },
        { title: word("وضعیت", "Status"), render: row => row.enabled ? word("فعال", "Enabled") : word("غیرفعال", "Disabled") },
        { title: word("مالک", "Owner"), render: row => row.owner_telegram_id ? <bdi>{row.owner_telegram_id}</bdi> : word("مالک میرانا", "Installation owner") },
        { title: word("عملیات", "Actions"), render: row => <div className="row-actions">
          <Button variant="secondary" onClick={() => openBot(row.bot_id)}>{word("مدیریت", "Manage")}</Button>
          <Button variant="secondary" onClick={() => setEditing(row)}>{word("ویرایش ربات", "Edit bot")}</Button>
          <Button variant="ghost" onClick={() => setChanging(row)}>{row.enabled ? word("غیرفعال‌کردن", "Disable") : word("فعال‌کردن", "Enable")}</Button>
        </div> },
      ]} />}
    </Section>
    {creating && <Dialog title={word("افزودن ربات فروش", "Add a sales bot")} onClose={() => setCreating(false)}>
      <Form action={word("ساخت ربات غیرفعال", "Create disabled bot")} onSave={async data => {
        await read(api.POST(path("/storefronts"), { body: {
          label: String(data.get("label") ?? "").trim(),
          token: String(data.get("token") ?? "").trim(),
          preset: data.get("preset") === "femify" ? "femify" : "standard",
          owner_telegram_id: ownerId(data),
        } }))
        setCreating(false)
        await refresh()
      }}>
        <Field label={word("نام ربات در پنل", "Admin display name")}><Input name="label" required maxLength={80} /></Field>
        <Field label={word("توکن BotFather", "BotFather token")}><Input name="token" type="password" dir="ltr" required minLength={31} maxLength={128} autoComplete="off" /></Field>
        <OwnerInput />
        <Field label={word("قالب اولیه", "Starting preset")}><Select name="preset">
          <option value="standard">{word("میرانا", "Mirana")}</option><option value="femify">🎀 Femify</option>
        </Select></Field>
      </Form>
    </Dialog>}
    {editing && <Dialog title={word("ویرایش ربات", "Edit bot")} onClose={() => setEditing(undefined)}>
      <Form onSave={async data => {
        await read(api.PUT(path("/storefronts/{bot_id}/identity"), {
          params: { path: { bot_id: editing.bot_id } }, body: {
            label: string(data, "label"), telegram_name: string(data, "telegram_name") || null,
            owner_telegram_id: ownerId(data), token: string(data, "token") || null,
          },
        }))
        setEditing(undefined)
        await refresh()
      }}>
        <Field label={word("نام ربات در پنل", "Admin display name")}><Input name="label" maxLength={80} defaultValue={editing.label} required /></Field>
        <Field label={word("نام نمایشی در تلگرام", "Telegram display name")}><Input name="telegram_name" maxLength={64} defaultValue={editing.telegram_name ?? ""} /></Field>
        <OwnerInput value={editing.owner_telegram_id} />
        <Field label={word("توکن تازهٔ همین ربات", "Replacement token for this bot")}
          hint={word("برای حفظ توکن فعلی، این فیلد را خالی بگذارید.", "Leave blank to keep the current token.")}>
          <Input name="token" type="password" dir="ltr" minLength={31} maxLength={128} autoComplete="off" />
        </Field>
      </Form>
    </Dialog>}
    {changing && <Dialog title={changing.label} onClose={() => setChanging(undefined)}>
      <Form action={changing.enabled ? word("غیرفعال‌کردن", "Disable") : word("فعال‌کردن", "Enable")}
        danger={changing.enabled} onSave={async () => {
          await read(api.PATCH(path("/storefronts/{bot_id}"), {
            params: { path: { bot_id: changing.bot_id } }, body: { enabled: !changing.enabled },
          }))
          setChanging(undefined)
          await refresh()
        }}>
        <p>{changing.enabled
          ? word("ربات پاسخ‌گویی و پردازش صف را متوقف می‌کند. داده‌ها برای فعال‌سازی بعدی حفظ می‌شوند.", "The bot pauses updates and jobs. Its data remains available for reactivation.")
          : word("ربات دریافت پیام‌ها و پردازش صف خودش را آغاز می‌کند.", "The bot starts receiving updates and processing its queue.")}</p>
      </Form>
    </Dialog>}
  </>
}

const transportLabels = {
  unconfigured: ["توکن تنظیم نشده", "Token unavailable"],
  disabled: ["متوقف", "Disabled"],
  unreachable: ["تلگرام در دسترس نیست", "Telegram unreachable"],
  polling: ["پولینگ", "Polling"],
  missing: ["وب‌هوک ثبت نشده", "Webhook missing"],
  mismatch: ["وب‌هوک مغایر با تنظیمات", "Unexpected webhook"],
  healthy: ["وب‌هوک فعال", "Webhook active"],
  degraded: ["خطای اخیر وب‌هوک", "Recent webhook error"],
} as const
const panelLabels: Record<string, readonly [string, string]> = {
  healthy: ["سالم", "Healthy"], degraded: ["اختلال", "Degraded"],
  down: ["قطع", "Down"], unknown: ["نامشخص", "Unknown"],
}

function StorefrontHealth({ onClose }: { onClose: () => void }) {
  const word = useWording()
  const query = useQuery({
    queryKey: ["storefront-health"], staleTime: 15_000,
    queryFn: () => read(api.GET(path("/storefronts/health"))),
  })
  return <Dialog title={word("سلامت ربات‌ها", "Bot health")} onClose={onClose}>
    <Button variant="secondary" disabled={query.isFetching} onClick={() => void query.refetch()}>{word("بررسی دوباره", "Refresh checks")}</Button>
    <ErrorNote error={query.error} />
    {query.isPending && <Loading />}
    {query.data?.map(bot => <Section key={bot.bot_id ?? "primary"} title={bot.label ?? word("ربات اصلی", "Main bot")}>
      <Details items={[
        [word("دریافت پیام", "Message delivery"), word(transportLabels[bot.transport][0], transportLabels[bot.transport][1])],
        [word("پیام‌های منتظر تلگرام", "Pending Telegram updates"), bot.pending_updates == null ? "—" : num(bot.pending_updates)],
        [word("کارهای آماده اجرا", "Due jobs"), bot.queue ? num(bot.queue.due) : "—"],
        [word("قدیمی‌ترین کار معوق", "Oldest overdue job"), bot.queue?.oldest_due_seconds == null
          ? "—" : word(`${num(bot.queue.oldest_due_seconds)} ثانیه`, `${bot.queue.oldest_due_seconds} seconds`)],
        [word("کارهای ناموفق", "Failed jobs"), bot.queue ? num(bot.queue.failed) : "—"],
        [word("زمان بررسی", "Checked at"), date(bot.checked_at)],
        [word("آخرین خطای وب‌هوک", "Last webhook error"), date(bot.webhook_error_at)],
      ]} />
      {bot.panels?.length ? <Table rows={bot.panels} columns={[
        { title: word("پنل", "Panel"), render: panel => panel.name },
        { title: word("وضعیت", "Status"), render: panel => {
          const state = panelLabels[panel.state]
          return state ? word(state[0], state[1]) : word("نامشخص", "Unknown")
        } },
        { title: word("آخرین بررسی", "Last checked"), render: panel => date(panel.checked_at) },
        { title: word("تأخیر (ms)", "Latency (ms)"), render: panel => panel.latency_ms == null ? "—" : num(panel.latency_ms) },
      ]} /> : <p>{bot.panels ? word("پنل اتصالی ثبت نشده است.", "No connection panel configured.") : word("اطلاعات پنل در دسترس نیست.", "Panel status unavailable.")}</p>}
    </Section>)}
  </Dialog>
}
