import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import { api, path, read, selectedBot, type Model } from "./api/client"
import { useSecure } from "./auth"
import { useWording } from "./preferences"
import { Button, Dialog, ErrorNote, Field, Form, Input, Loading, PageHeader, Section, Select, Table } from "./ui"

type Storefront = Model<"StorefrontOut">
const registryKey = ["storefronts"] as const
const list = () => read(api.GET(path("/storefronts")))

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
  const secure = useSecure()
  const queries = useQueryClient()
  const registry = useQuery({ queryKey: registryKey, queryFn: list })
  const [creating, setCreating] = useState(false)
  const [changing, setChanging] = useState<Storefront>()
  const refresh = () => queries.invalidateQueries({ queryKey: registryKey })

  return <>
    <PageHeader title={word("ربات‌های فروش", "Sales bots")}
      description={word("هر ربات توکن، پلن‌ها و مشتریان خودش را دارد.", "Each bot has its own token, plans and customers.")}
      actions={<Button onClick={() => setCreating(true)}>{word("افزودن ربات", "Add bot")}</Button>} />
    <Section>
      <ErrorNote error={registry.error} />
      {registry.isPending ? <Loading /> : <Table rows={(registry.data ?? []).map(row => ({ ...row, id: row.bot_id }))} columns={[
        { title: word("نام", "Name"), render: row => <bdi>{row.label}</bdi> },
        { title: word("نام کاربری تلگرام", "Telegram username"), render: row => <bdi>@{row.username}</bdi> },
        { title: word("وضعیت", "Status"), render: row => row.enabled ? word("فعال", "Enabled") : word("غیرفعال", "Disabled") },
        { title: word("عملیات", "Actions"), render: row => <div className="row-actions">
          <Button variant="secondary" onClick={() => openBot(row.bot_id)}>{word("مدیریت", "Manage")}</Button>
          <Button variant="ghost" onClick={() => setChanging(row)}>{row.enabled ? word("غیرفعال‌کردن", "Disable") : word("فعال‌کردن", "Enable")}</Button>
        </div> },
      ]} />}
    </Section>
    {creating && <Dialog title={word("افزودن ربات فروش", "Add a sales bot")} onClose={() => setCreating(false)}>
      <Form action={word("ساخت ربات غیرفعال", "Create disabled bot")} onSave={async data => {
        await secure(() => read(api.POST(path("/storefronts"), { body: {
          label: String(data.get("label") ?? "").trim(),
          token: String(data.get("token") ?? "").trim(),
          preset: data.get("preset") === "femify" ? "femify" : "standard",
        } })))
        setCreating(false)
        await refresh()
      }}>
        <Field label={word("نام ربات در پنل", "Admin display name")}><Input name="label" required maxLength={80} /></Field>
        <Field label={word("توکن BotFather", "BotFather token")}><Input name="token" type="password" dir="ltr" required minLength={31} maxLength={128} autoComplete="off" /></Field>
        <Field label={word("قالب اولیه", "Starting preset")}><Select name="preset">
          <option value="standard">{word("میرانا", "Mirana")}</option><option value="femify">🎀 Femify</option>
        </Select></Field>
      </Form>
    </Dialog>}
    {changing && <Dialog title={changing.label} onClose={() => setChanging(undefined)}>
      <Form action={changing.enabled ? word("غیرفعال‌کردن", "Disable") : word("فعال‌کردن", "Enable")}
        danger={changing.enabled} onSave={async () => {
          await secure(() => read(api.PATCH(path("/storefronts/{bot_id}"), {
            params: { path: { bot_id: changing.bot_id } }, body: { enabled: !changing.enabled },
          })))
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
