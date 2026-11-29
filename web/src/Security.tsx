import { useQuery, useQueryClient } from "@tanstack/react-query"
import { startRegistration, type PublicKeyCredentialCreationOptionsJSON } from "@simplewebauthn/browser"
import { Fingerprint, KeyRound, Laptop, Send, ShieldCheck } from "lucide-react"
import { useState } from "react"
import { Link } from "react-router-dom"
import { api, ApiError, path, read, rememberSession, type Model } from "./api/client"
import { can, sessionKey, useSecure, useSession } from "./auth"
import { date, digits, num, optionalInteger, integer, string } from "./format"
import { EditButton, Listing } from "./Lists"
import { usePreferences, useWording, type InterfaceTheme } from "./preferences"
import { Button, Check, Details, Dialog, Empty, ErrorNote, Field, Form, Input, Loading, PageHeader, Section, Select, Status, usePagination } from "./ui"

function AuthenticatorQr({ rows }: { rows: string[] }) {
  const modules = []
  for (const [y, row] of rows.entries()) {
    for (let x = 0; x < row.length; x += 1) {
      if (row[x] === "1") modules.push(`M${x} ${y}h1v1h-1z`)
    }
  }
  const size = rows.length
  return <svg className="totp-qr" viewBox={`0 0 ${size} ${size}`} width={size} height={size}
    role="img" aria-label="QR راه‌اندازی رمزساز" shapeRendering="crispEdges">
    <rect width={size} height={size} fill="#fff" />
    <path d={modules.join("")} fill="#000" />
  </svg>
}

function TelegramAccess({ showTitle = true }: { showTitle?: boolean }) {
  const cache = useQueryClient()
  const secure = useSecure()
  const word = useWording()
  const session = useSession()
  const [dialog, setDialog] = useState<"issue" | "revoke" | "confirm">()
  const [grant, setGrant] = useState<Model<"TelegramGrantOut">>()
  const [copied, setCopied] = useState(false)
  const queryKey = ["security", "telegram"]
  const query = useQuery({
    queryKey,
    queryFn: () => read(api.GET(path("/auth/telegram"))),
    refetchInterval: state => state.state.data?.pending_until || state.state.data?.elevated_until ? 4000 : false,
  })
  const access = query.data
  const description = !access ? "" : !access.linked
    ? word("شناسهٔ عددی تلگرام را در پروفایل خود در بخش «مدیران» ثبت کنید.", "Set your numeric Telegram ID on your administrator profile.")
    : access.persistent_owner ? word("فعال تا زمان لغو", "Active until revoked")
    : access.active_until ? word("نشست فعال تا", "Active until") + " " + date(access.active_until)
      : access.pending_until ? word("در انتظار ورود · مهلت کد تا", "Awaiting sign-in · code expires at") + " " + date(access.pending_until)
        : access.available ? word("برای مدیریت در پیوی ربات، یک کد ورود بسازید.", "Create a sign-in code to manage the bot in private chat.")
          : word("این قابلیت به ربات تنظیم‌شده، تأیید دومرحله‌ای و مجوز مدیریت نیاز دارد.", "Set up the bot and two-step verification to use Telegram administration.")
  function close() { setDialog(undefined); setGrant(undefined); setCopied(false) }
  return <Section title={showTitle ? word("مدیریت در تلگرام", "Telegram administration") : undefined}>
    <ErrorNote error={query.error} />{query.isPending && <Loading />}
    {access && <div className="security-line">
      <Send size={22} aria-hidden="true" />
      <div><strong>{word("گفت‌وگوی خصوصی ربات میرانا", "Private chat with the Mirana bot")}</strong><p>{description}</p>
        {access.elevated_until && <p>{word("عملیات حساس مجاز تا", "Sensitive actions confirmed until")} {date(access.elevated_until)}</p>}
      </div>
      <div className="toolbar telegram-access-actions">
        {!access.linked && can(session, "admins.read") && <Link to="/admins" className="button button-secondary">{word("مدیران", "Administrators")}</Link>}
        {access.available && !access.persistent_owner && <Button variant="secondary" onClick={() => setDialog("issue")}>{word("ساخت کد ورود", "Create sign-in code")}</Button>}
        {access.persistent_owner && <Button variant="secondary" onClick={() => setDialog("confirm")}>{word("تأیید عملیات حساس", "Confirm sensitive actions")}</Button>}
        {(access.persistent_owner || access.active_until || access.pending_until) &&
          <Button variant="ghost" onClick={() => setDialog("revoke")}>{word("قطع دسترسی", "Revoke access")}</Button>}
      </div>
    </div>}
    {dialog === "issue" && <Dialog title="ورود به مدیریت تلگرام" onClose={close}>
      {grant ? <>
        <p>این دستور را تا {date(grant.expires_at)} در پیوی ربات میرانا بفرستید. کد یک‌بار قابل استفاده است.</p>
        <code className="secret-value" dir="ltr">{`/admin ${grant.code}`}</code>
        <div className="toolbar">
          {navigator.clipboard && <Button onClick={async () => {
            try {
              await navigator.clipboard.writeText(`/admin ${grant.code}`)
              setCopied(true)
            } catch {
              setCopied(false)
            }
          }}>کپی دستور</Button>}
          <Button variant="secondary" onClick={close}>بستن</Button>
        </div>
        {copied && <p role="status">دستور کپی شد.</p>}
      </> : <Form action="ساخت کد ورود" cancel={close} onSave={async () => {
        setGrant(await secure(() => read(api.POST(path("/auth/telegram")))))
        await cache.invalidateQueries({ queryKey })
      }}>
        <p>{session.role === "owner" ? "کد تا سه دقیقه معتبر است. پس از فعال‌سازی، دسترسی مالک در پیوی تا زمان لغو فعال می‌ماند." : "کد تازه حداکثر سه دقیقه اعتبار دارد و جایگزین دسترسی قبلی تلگرام می‌شود."}</p>
      </Form>}
    </Dialog>}
    {dialog === "confirm" && <Dialog title={word("تأیید عملیات حساس", "Confirm sensitive actions")} onClose={close}>
      <Form action={word("تأیید", "Confirm")} cancel={close} onSave={async () => {
        await secure(() => read(api.POST(path("/auth/telegram/confirm"))))
        await cache.invalidateQueries({ queryKey })
        close()
      }}>
        <p>{word("تأیید هویت اجازهٔ انجام عملیات حساس را در پیوی ربات تا پنج دقیقه فعال می‌کند.", "Identity confirmation enables sensitive actions in the private bot chat for up to five minutes.")}</p>
      </Form>
    </Dialog>}
    {dialog === "revoke" && <Dialog title="قطع دسترسی تلگرام" onClose={close}>
      <Form action="قطع دسترسی" danger cancel={close} onSave={async () => {
        await read(api.DELETE(path("/auth/telegram")))
        close()
        await cache.invalidateQueries({ queryKey })
      }}>
        <p>نشست تلگرام و کد ورود فعلی بی‌اعتبار می‌شوند.</p>
      </Form>
    </Dialog>}
  </Section>
}

export function TelegramManagement() {
  const word = useWording()
  return <>
    <PageHeader title={word("مدیریت در تلگرام", "Telegram administration")} description={word("دسترسی مدیریت را برای گفت‌وگوی خصوصی ربات فعال کنید.", "Authorize administration in the bot’s private chat.")} />
    <TelegramAccess showTitle={false} />
  </>
}

export function Security() {
  const cache = useQueryClient()
  const secure = useSecure()
  const word = useWording()
  const preferences = usePreferences()
  const account = useSession()
  const [mode, setMode] = useState<"totp" | "recovery" | "passkey" | "password">()
  const [totp, setTotp] = useState<Model<"TotpSetupOut">>()
  const [codes, setCodes] = useState<string[]>()
  const [success, setSuccess] = useState("")
  const [revoke, setRevoke] = useState<Model<"DeviceSessionOut">>()
  const [remove, setRemove] = useState<Model<"PasskeyOut">>()
  const sessions = useQuery({ queryKey: ["security", "sessions"], queryFn: () => read(api.GET(path("/auth/sessions"))) })
  const keys = useQuery({ queryKey: ["security", "passkeys"], queryFn: () => read(api.GET(path("/auth/passkeys"))) })
  function close() { setMode(undefined); setTotp(undefined); setCodes(undefined) }
  return <>
    <PageHeader title={word("امنیت حساب", "Account settings")} description={word("زبان، ظاهر، رمز عبور و روش‌های تأیید هویت حساب شما", "Customize the interface and manage your password and sign-in methods")} />
    {success && <p role="status" className="notice">{success}</p>}
    <div className="dashboard-grid">
      <Section title={word("ظاهر پنل", "Appearance")}>
        <div className="field-grid account-preferences">
          <Field label={word("زبان رابط پنل", "Interface language")}>
            <Select value={preferences.language} onChange={event => preferences.setLanguage(event.target.value === "en" ? "en" : "fa")}>
              <option value="fa">فارسی</option><option value="en">English</option>
            </Select>
          </Field>
          <Field label={word("پوسته", "Theme")}>
            <Select value={preferences.theme} onChange={event => preferences.setTheme(event.target.value as InterfaceTheme)}>
              <option value="system">{word("مطابق دستگاه", "Use system setting")}</option>
              <option value="light">{word("روشن", "Light")}</option><option value="dark">{word("تیره", "Dark")}</option>
            </Select>
          </Field>
        </div>
      </Section>
      <Section title={word("رمز عبور", "Password")} actions={<Button variant="secondary" onClick={() => setMode("password")}>{word("تغییر رمز عبور", "Change password")}</Button>}>
        <p className="account-preferences">{word("با تغییر رمز، نشست‌های فعال وب و تلگرام پایان می‌یابند.", "Changing your password ends your active web and Telegram sessions.")}</p>
      </Section>
    </div>
    <div className="dashboard-grid">
      <Section title={word("تأیید دومرحله‌ای", "Two-step verification")} actions={<Status value={account.second_factor_enabled ? "active" : "disabled"} />}>
        <div className="security-line"><ShieldCheck size={22} /><div><strong>{word("برنامهٔ رمزساز", "Authenticator app")}</strong><p>{word("ورود با کد شش‌رقمی یک‌بارمصرف", "Sign in with a six-digit one-time code")}</p></div><Button variant="secondary" onClick={() => setMode("totp")}>{account.totp_enabled ? word("تغییر رمزساز", "Change authenticator") : word("فعال‌کردن رمزساز", "Set up authenticator")}</Button></div>
        {account.second_factor_enabled && <div className="security-line"><KeyRound size={22} /><div><strong>{word("کد بازیابی", "Recovery codes")}</strong><p>{word("ورود هنگام دسترسی نداشتن به رمزساز یا کلید عبور", "Sign in if you cannot use your usual verification method")}</p></div><Button variant="secondary" onClick={() => setMode("recovery")}>{word("ساخت کدهای جدید", "Generate new codes")}</Button></div>}
      </Section>
      <Section title={word("کلیدهای عبور", "Passkeys")} actions={<Button variant="secondary" onClick={() => setMode("passkey")}>{word("افزودن کلید", "Add passkey")}</Button>}>
        <ErrorNote error={keys.error} />{keys.isPending && <Loading />}
        {keys.data?.length === 0 && <Empty>{word("هنوز کلید عبوری ثبت نشده است.", "No passkeys registered.")}</Empty>}
        {keys.data?.map(key => <div className="security-line" key={key.id}><Fingerprint size={22} /><div><strong>{key.label}</strong></div><Button variant="ghost" onClick={() => setRemove(key)}>{word("حذف", "Remove")}</Button></div>)}
      </Section>
    </div>
    <TelegramAccess />
    <Section title={word("نشست‌های باز", "Active sessions")}>
      <ErrorNote error={sessions.error} />{sessions.isPending && <Loading />}
      {sessions.data?.map(item => <div className="security-line" key={item.id}><Laptop size={22} /><div>
        <strong>{item.current ? word("نشست فعلی", "Current session") : word("ورود در", "Signed in") + " " + date(item.created_at)}</strong>
        <p>{word("آخرین فعالیت", "Last active")} {date(item.last_seen_at)} · {word("انقضا", "Expires")} {date(item.expires_at)}</p>
      </div>{!item.current && <Button variant="secondary" onClick={() => setRevoke(item)}>{word("پایان نشست", "End session")}</Button>}</div>)}
    </Section>
    {mode === "password" && <Dialog title={word("تغییر رمز عبور", "Change password")} onClose={close}>
      <Form action={word("ذخیرهٔ رمز جدید", "Save new password")} cancel={close} onSave={async data => {
        const password = String(data.get("password") ?? "")
        if (password !== data.get("repeat")) throw new Error(word("تکرار رمز با رمز جدید یکی نیست.", "The two passwords do not match."))
        try {
          await secure(() => read(api.PUT(path("/auth/password"), { body: { password } })))
        } catch (error) {
          if (error instanceof ApiError && error.status === 400) throw new Error(word("رمز جدیدی متفاوت با رمز فعلی انتخاب کنید.", "Choose a password different from your current one."), { cause: error })
          throw error
        }
        await cache.cancelQueries()
        rememberSession(null)
        cache.setQueryData(sessionKey, null)
      }}>
        <Field label={word("رمز جدید", "New password")} hint={word("حداقل ۱۲ نویسه", "At least 12 characters")}><Input name="password" type="password" dir="ltr" autoComplete="new-password" required minLength={12} maxLength={128} /></Field>
        <Field label={word("تکرار رمز جدید", "Confirm new password")}><Input name="repeat" type="password" dir="ltr" autoComplete="new-password" required minLength={12} maxLength={128} /></Field>
      </Form>
    </Dialog>}
    {mode === "totp" && <Dialog title={account.totp_enabled ? "تغییر برنامهٔ رمزساز" : "فعال‌کردن برنامهٔ رمزساز"} onClose={close}>
      {totp ? <Form key={totp.token} action="ثبت رمزساز" cancel={close} onSave={async data => {
        const code = digits(string(data, "code"))
        if (!/^\d{6}$/.test(code)) throw new Error("کد شش‌رقمی را وارد کنید.")
        try {
          await secure(() => read(api.POST(path("/auth/totp/finish"), { body: { token: totp.token, code } })))
        } catch (error) {
          if (error instanceof ApiError && error.status === 400) {
            throw new Error("کد با این رمزساز هم‌خوانی ندارد. کد تازهٔ حساب میرانا را وارد کنید.", { cause: error })
          }
          if (error instanceof ApiError && error.status === 410) {
            throw new Error("مهلت راه‌اندازی تمام شد. «ساخت کلید تازه» را بزنید و QR جدید را اسکن کنید.", { cause: error })
          }
          throw error
        }
        close()
        setSuccess("رمزساز جدید فعال شد.")
        await Promise.all([cache.invalidateQueries({ queryKey: sessionKey }), cache.invalidateQueries({ queryKey: ["security", "sessions"] })])
      }}>
        <p>در برنامهٔ رمزساز گزینهٔ اسکن QR را بزنید و سپس کد شش‌رقمی حساب میرانا را وارد کنید.</p>
        <AuthenticatorQr rows={totp.qr_rows} />
        <details>
          <summary>ورود دستی کلید</summary>
          <code className="secret-value" dir="ltr">{totp.secret}</code>
        </details>
        {!account.second_factor_enabled && <p>پس از فعال‌سازی، برای ورود دوباره از کد شش‌رقمی بعدی استفاده کنید.</p>}
        <Field label="کد شش‌رقمی"><Input name="code" dir="ltr" inputMode="numeric" autoComplete="one-time-code" required maxLength={6} /></Field>
        <div><Button variant="ghost" onClick={() => setTotp(undefined)}>ساخت کلید تازه</Button></div>
      </Form> : <Form action="ساخت کلید رمزساز" cancel={close} onSave={async () => {
        setTotp(await secure(() => read(api.POST(path("/auth/totp/start")))))
      }}><p>{account.totp_enabled ? "با ثبت کد، کلید رمزساز قبلی جایگزین می‌شود." : "با ساخت کلید، QR راه‌اندازی در همین پنجره نمایش داده می‌شود."}</p></Form>}
    </Dialog>}
    {mode === "recovery" && <Dialog title="کدهای بازیابی" onClose={close}>
      {codes ? <>
        <p>کدها را در محل امن نگه دارید. هر کد یک‌بار قابل استفاده است.</p>
        <ul className="recovery-codes" dir="ltr">{codes.map(code => <li key={code}><code>{code}</code></li>)}</ul>
        <Button onClick={close}>بستن</Button>
      </> : <Form action="ساخت کدهای بازیابی" cancel={close} onSave={async () => {
        const result = await secure(() => read(api.POST(path("/auth/recovery"))))
        setCodes(result.codes ?? [])
      }}><p>با ساخت کدهای جدید، کدهای بازیابی قبلی بی‌اعتبار می‌شوند.</p></Form>}
    </Dialog>}
    {mode === "passkey" && <Dialog title="افزودن کلید عبور" onClose={close}>
      <Form action="ثبت کلید در دستگاه" cancel={close} onSave={async data => {
        const result = await secure(() => read(api.POST(path("/auth/passkeys/start"))))
        if (typeof result.token !== "string" || !result.public_key) throw new Error("آماده‌سازی کلید عبور ناموفق بود.")
        const token = result.token
        const credential = await startRegistration({ optionsJSON: result.public_key as PublicKeyCredentialCreationOptionsJSON }).catch(() => { throw new Error("ثبت کلید در دستگاه انجام نشد.") })
        await secure(() => read(api.POST(path("/auth/passkeys/finish"), { body: { token, label: string(data, "label"), credential: credential as unknown as Record<string, unknown> } })))
        setSuccess("کلید عبور ثبت شد.")
        close()
        await Promise.all([cache.invalidateQueries({ queryKey: ["security", "passkeys"] }), cache.invalidateQueries({ queryKey: sessionKey })])
      }}>
        <Field label="نام کلید"><Input name="label" required maxLength={80} placeholder="مثل لپ‌تاپ کاری" /></Field>
        {!account.second_factor_enabled && <p>پس از ثبت اولین کلید عبور، دوباره وارد پنل شوید.</p>}
      </Form>
    </Dialog>}
    {revoke && <Dialog title="پایان نشست دیگر" onClose={() => setRevoke(undefined)}>
      <Form action="پایان نشست" danger cancel={() => setRevoke(undefined)} onSave={async () => {
        await secure(() => read(api.DELETE(path("/auth/sessions/{session_id}"), { params: { path: { session_id: revoke.id } } })))
        await cache.invalidateQueries({ queryKey: ["security", "sessions"] })
        setRevoke(undefined)
        setSuccess("نشست انتخاب‌شده پایان یافت.")
      }}><p>دسترسی نشست ایجادشده در {date(revoke.created_at)} قطع می‌شود.</p></Form>
    </Dialog>}
    {remove && <Dialog title="حذف کلید عبور" onClose={() => setRemove(undefined)}>
      <Form action="حذف کلید" danger cancel={() => setRemove(undefined)} onSave={async () => {
        await secure(() => read(api.DELETE(path("/auth/passkeys/{credential_id}"), { params: { path: { credential_id: remove.id } } })))
        await cache.invalidateQueries({ queryKey: ["security", "passkeys"] })
        setRemove(undefined)
        setSuccess("کلید عبور حذف شد.")
      }}><p>کلید «{remove.label}» دیگر برای ورود به این حساب استفاده نمی‌شود.</p></Form>
    </Dialog>}
  </>
}

export function Admins() {
  const { offset, limit, setOffset } = usePagination()
  const [editor, edit] = useState<Model<"AdminOut"> | "new">()
  const [secret, setSecret] = useState("")
  const session = useSession()
  const write = can(session, "admins.write")
  const secure = useSecure()
  const cache = useQueryClient()
  const query = useQuery({ queryKey: ["admins", offset], queryFn: () => read(api.GET(path("/admins"), { params: { query: { offset, limit } } })) })
  const roles = useQuery({ queryKey: ["roles", "options"], enabled: can(session, "roles.read"), queryFn: () => read(api.GET(path("/roles"), { params: { query: { limit: 100 } } })) })
  const row = editor && editor !== "new" ? editor : undefined
  const close = () => { edit(undefined); setSecret("") }
  return <>
    <PageHeader title="مدیران" description="حساب‌های مدیریت، نقش‌ها و وضعیت دسترسی" actions={write && <Button onClick={() => edit("new")}>افزودن مدیر</Button>} />
    <Listing query={query} onPage={setOffset} columns={[
      { title: "نام کاربری", render: item => <bdi>{item.username}</bdi> }, { title: "نقش", render: item => roles.data?.items.find(role => role.id === item.role_id)?.label ?? num(item.role_id) },
      { title: "وضعیت", render: item => <Status value={item.status} /> }, { title: "آخرین ورود", render: item => date(item.last_login) },
      ...(write ? [{ title: "عملیات", render: (value: Model<"AdminOut">) => <EditButton onClick={() => edit(value)}>ویرایش</EditButton> }] : []),
    ]} />
    {editor && <Dialog title={row ? "ویرایش حساب مدیر" : "افزودن مدیر"} onClose={close}>
      {secret ? <><p>کلید برنامهٔ رمزساز حساب جدید را از راه امن به مدیر برسانید. این کلید همین‌جا نمایش داده می‌شود.</p><code className="secret-value" dir="ltr">{secret}</code><Button onClick={close}>بستن</Button></> :
        <Form cancel={close} onSave={async data => {
          const telegram_id = optionalInteger(data.get("telegram"))
          const role_id = integer(data.get("role"))
          if (row) {
            const status = string(data, "status") as "active" | "disabled"
            await secure(() => read(api.PATCH(path("/admins/{admin_id}"), { params: { path: { admin_id: row.id } }, body: { telegram_id, role_id, status } })))
            close()
          } else {
            const result = await secure(() => read(api.POST(path("/admins"), { body: {
              telegram_id, role_id, username: string(data, "username"), password: String(data.get("password")),
            } })))
            setSecret(result.totp_secret)
          }
          await cache.invalidateQueries({ queryKey: ["admins"] })
        }}>
          {row ? <Details items={[["نام کاربری", <bdi>{row.username}</bdi>]]} /> : <>
            <Field label="نام کاربری"><Input name="username" dir="ltr" required maxLength={64} /></Field>
            <Field label="رمز عبور اولیه" hint="حداقل ۱۲ نویسه"><Input name="password" type="password" autoComplete="new-password" dir="ltr" required minLength={12} maxLength={128} /></Field>
          </>}
          {roles.data ? <Field label="نقش"><Select name="role" defaultValue={row?.role_id ?? ""} required>
            <option value="">انتخاب کنید</option>
            {row && !roles.data.items.some(item => item.id === row.role_id) && <option value={row.role_id}>{num(row.role_id)}</option>}
            {roles.data.items.map(role => <option value={role.id} key={role.id}>{role.label}</option>)}
          </Select></Field> : <Field label="شناسهٔ نقش"><Input name="role" defaultValue={row?.role_id} dir="ltr" inputMode="numeric" required /></Field>}
          <Field label="شناسهٔ تلگرام"><Input name="telegram" dir="ltr" inputMode="numeric" defaultValue={row?.telegram_id ?? ""} /></Field>
          {row && <Field label="وضعیت"><Select name="status" defaultValue={row.status}><option value="active">فعال</option><option value="disabled">غیرفعال</option></Select></Field>}
        </Form>}
    </Dialog>}
  </>
}

export function Roles() {
  const { offset, limit, setOffset } = usePagination()
  const [editor, edit] = useState<Model<"RoleOut"> | "new">()
  const [remove, setRemove] = useState(false)
  const write = can(useSession(), "roles.write")
  const cache = useQueryClient()
  const secure = useSecure()
  const query = useQuery({ queryKey: ["roles", offset], queryFn: () => read(api.GET(path("/roles"), { params: { query: { offset, limit } } })) })
  const permissions = useQuery({ queryKey: ["permissions"], enabled: write, queryFn: () => read(api.GET(path("/permissions"))) })
  const close = () => { edit(undefined); setRemove(false) }
  const row = editor && editor !== "new" ? editor : undefined
  const editable = write && row?.key !== "owner"
  return <>
    <PageHeader title="نقش‌ها و دسترسی‌ها" description="تعیین عملیات مجاز برای هر نقش مدیریتی" actions={write && <Button onClick={() => edit("new")}>افزودن نقش</Button>} />
    <Listing query={query} onPage={setOffset} columns={[
      { title: "نام نقش", render: item => item.label }, { title: "شناسهٔ نقش", render: item => <bdi>{item.key}</bdi> },
      { title: "مجوزها", render: item => num(item.permissions?.length ?? 0) }, { title: "عملیات", render: item => <EditButton onClick={() => edit(item)} /> },
    ]} />
    {editor && <Dialog title={row?.label ?? "افزودن نقش"} onClose={close}>
      {!editable && <Details items={[["شناسهٔ نقش", <bdi>{row?.key}</bdi>], ["مجوزها", <ul className="permission-summary">{row?.permissions?.map(permission => <li key={permission}><bdi>{permission}</bdi></li>)}</ul>]]} />}
      {editable && remove && row && <Form danger action="حذف نقش" cancel={() => setRemove(false)} onSave={async () => {
        await secure(() => read(api.DELETE(path("/roles/{role_id}"), { params: { path: { role_id: row.id } } })))
        await cache.invalidateQueries({ queryKey: ["roles"] })
        close()
      }}><p>حذف نقش «{row.label}» را تأیید کنید.</p></Form>}
      {editable && !remove && <>
        <ErrorNote error={permissions.error} />{permissions.isPending && <Loading />}
        {permissions.data && <Form cancel={close} onSave={async data => {
          const body = { key: string(data, "key"), label: string(data, "label"), permissions: data.getAll("permissions").map(String) }
          if (row) await secure(() => read(api.PUT(path("/roles/{role_id}"), { params: { path: { role_id: row.id } }, body })))
          else await secure(() => read(api.POST(path("/roles"), { body })))
          await cache.invalidateQueries({ queryKey: ["roles"] })
          close()
        }}>
          <Field label="نام نقش"><Input name="label" defaultValue={row?.label} required maxLength={64} /></Field>
          <Field label="شناسهٔ نقش"><Input name="key" defaultValue={row?.key} readOnly={!!row} dir="ltr" required maxLength={64} /></Field>
          <fieldset className="choice-grid"><legend>مجوزهای نقش</legend>
            {permissions.data.map(permission => <Check key={permission} name="permissions" value={permission} defaultChecked={row?.permissions?.includes(permission)}><bdi>{permission}</bdi></Check>)}
          </fieldset>
        </Form>}
        {row && <Button variant="danger" onClick={() => setRemove(true)}>حذف نقش</Button>}
      </>}
    </Dialog>}
  </>
}
