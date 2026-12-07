import { useQueryClient } from "@tanstack/react-query"
import { startAuthentication, type PublicKeyCredentialRequestOptionsJSON } from "@simplewebauthn/browser"
import { ArrowDownLeft, Check, Eye, EyeOff, Fingerprint, KeyRound, LockKeyhole, ShieldCheck } from "lucide-react"
import { createContext, useContext, useEffect, useId, useRef, useState, type ReactNode } from "react"
import { api, ApiError, path, read, rememberSession, type Model, type Session } from "./api/client"
import { digits, string } from "./format"
import { useWording } from "./preferences"
import { Button, Dialog, Field, Form, Input } from "./ui"

export const sessionKey = ["session"]
const SessionContext = createContext<Session | null>(null)
export const SessionProvider = SessionContext.Provider

export function useSession() {
  const session = useContext(SessionContext)
  if (!session) throw new Error("نشست مدیریت در دسترس نیست.")
  return session
}
export function can(session: Session, ...permissions: string[]) {
  return session.permissions.includes("*") || permissions.some(permission => session.permissions.includes(permission))
}

export function Brand() {
  const word = useWording()
  return <div className="brand"><span className="brand-mark"><ArrowDownLeft size={23} strokeWidth={2.8} /></span><div><strong>{word("میرانا", "Mirana")}</strong><small>{word("پنل مدیریت", "Admin panel")}</small></div></div>
}
const factorLabels = { totp: "برنامهٔ رمزساز", passkey: "کلید عبور", recovery: "کد بازیابی" }
const factorEnglish = { totp: "Authenticator app", passkey: "Passkey", recovery: "Recovery code" }
type Challenge = Model<"ChallengeOut">

function Credentials({ onSubmit, elevated, offerCode = false }: {
  onSubmit: (password: string, username: string, code: string) => Promise<void>; elevated: boolean; offerCode?: boolean;
}) {
  const word = useWording()
  const [visible, setVisible] = useState(false)
  const passwordId = useId()
  return <Form action={elevated ? word("ادامه", "Continue") : word("ادامهٔ ورود", "Sign in")} onSave={async data => {
    const code = digits(string(data, "initial-code"))
    if (code && !/^\d{6}$/.test(code)) throw new Error(word("کد شش‌رقمی را وارد کنید.", "Enter the six-digit code."))
    await onSubmit(String(data.get("password")), string(data, "username"), code)
  }}>
    {!elevated && <Field label={word("نام کاربری", "Username")}><Input name="username" autoComplete="username" dir="ltr" required maxLength={64} /></Field>}
    <div className="field">
      <label htmlFor={passwordId}>{word("رمز عبور", "Password")}</label>
      <span className="password-input"><Input id={passwordId} name="password" type={visible ? "text" : "password"} autoComplete="current-password" dir="ltr" required maxLength={128} />
        <Button variant="ghost" size="icon" aria-label={visible ? word("پنهان‌کردن رمز", "Hide password") : word("نمایش رمز", "Show password")} onClick={() => setVisible(!visible)}>{visible ? <EyeOff size={18} /> : <Eye size={18} />}</Button>
      </span>
    </div>
    {offerCode && <Field label={word("کد رمزساز (اختیاری)", "Authenticator code (optional)")}
      hint={word("اگر از رمزساز استفاده می‌کنی، با وارد کردن کد اینجا تأیید در همین صفحه کامل می‌شود.", "Enter your authenticator code here to confirm in one step.")}>
      <Input name="initial-code" autoComplete="one-time-code" inputMode="numeric" dir="ltr" maxLength={6} />
    </Field>}
  </Form>
}

function FactorForm({ challenge, finish, back }: { challenge: Challenge; finish: (answer: Model<"Answer">) => Promise<void>; back: () => void }) {
  const word = useWording()
  const [method, setMethod] = useState<Model<"Factor">>(challenge.factors[0] ?? "totp")
  const code = useRef<HTMLInputElement>(null)
  useEffect(() => { code.current?.focus() }, [method])
  return <>
    <div className="factor-tabs" aria-label={word("روش تأیید هویت", "Verification method")}>
      {challenge.factors.map(item => <Button key={item} variant={method === item ? "primary" : "secondary"} aria-pressed={method === item} onClick={() => setMethod(item)}>{word(factorLabels[item], factorEnglish[item])}</Button>)}
    </div>
    <Form key={method} action={method === "passkey" ? word("استفاده از کلید عبور", "Use passkey") : word("تأیید و ادامه", "Verify and continue")} cancel={back} onSave={async data => {
      if (method === "passkey") {
        if (!challenge.public_key) throw new Error("کلید عبور برای این حساب در دسترس نیست.")
        const optionsJSON = challenge.public_key as unknown as PublicKeyCredentialRequestOptionsJSON
        const credential = await startAuthentication({ optionsJSON }).catch(() => { throw new Error("تأیید کلید عبور انجام نشد.") })
        await finish({ method, token: challenge.token, credential: credential as unknown as Model<"Answer">["credential"] })
      } else {
        const value = string(data, "code")
        const normalized = method === "totp" ? digits(value) : value
        if (method === "totp" && !/^\d{6}$/.test(normalized)) throw new Error(word("کد شش‌رقمی را وارد کنید.", "Enter the six-digit code."))
        await finish({ method, token: challenge.token, code: normalized })
      }
    }}>
      {method === "passkey" ? <p className="muted">{word("دستگاه از شما می‌خواهد هویت خود را با کلید عبور تأیید کنید.", "Your device will prompt you to verify with a passkey.")}</p> :
        <Field label={method === "totp" ? word("کد شش‌رقمی", "Six-digit code") : word("کد بازیابی", "Recovery code")} hint={method === "totp" ? word("کد فعلی را از برنامهٔ رمزساز بردارید.", "Use the current code from your authenticator app.") : word("هر کد بازیابی یک‌بار قابل استفاده است.", "Each recovery code can be used once.")}>
          <Input ref={code} name="code" autoComplete="one-time-code" inputMode={method === "totp" ? "numeric" : "text"} dir="ltr" required maxLength={method === "totp" ? 6 : 32} />
        </Field>}
    </Form>
  </>
}

export function LoginPage() {
  const word = useWording()
  const [challenge, setChallenge] = useState<Challenge>()
  const query = useQueryClient()
  function signedIn(session: Session) {
    rememberSession(session)
    query.setQueryData(sessionKey, session)
  }
  return <main className="login-page">
    <div className="login-frame">
      <div className="login-main">
        <Brand />
        <div className="login-content">
          <div className="login-icon">{challenge ? <Fingerprint size={24} /> : <LockKeyhole size={24} />}</div>
          <h1>{challenge ? word("تأیید هویت", "Verify your identity") : word("ورود به پنل مدیریت", "Sign in to administration")}</h1>
          <p className="login-description">{challenge ? word("روش تأیید هویت خود را انتخاب کنید.", "Choose a verification method.") : word("برای مدیریت ربات و اشتراک‌ها وارد حساب مدیر شوید.", "Sign in to manage the bot and subscriptions.")}</p>
          {challenge ? <FactorForm challenge={challenge} back={() => setChallenge(undefined)} finish={async body => {
            signedIn(await read(api.POST(path("/auth/login/finish"), { body })))
          }} /> : <Credentials elevated={false} onSubmit={async (password, username) => {
            const result = await read(api.POST(path("/auth/login/start"), { body: { password, username } }))
            if ("token" in result) setChallenge(result)
            else signedIn(result)
          }} />}
        </div>
        <p className="login-help">{word("ساخت نخستین حساب مدیر", "Create the first administrator")} <code dir="ltr">botctl create-owner</code></p>
      </div>
      <aside className="login-rail">
        <ShieldCheck size={35} strokeWidth={1.5} />
        <h2>{word("امنیت ورود", "Sign-in security")}</h2>
        <p>{word("برای حسابی که تأیید دومرحله‌ای دارد، پس از رمز عبور روش تأیید هویت را انتخاب کنید.", "For accounts with two-step verification, choose a verification method after entering your password.")}</p>
        <ol>
          <li className={!challenge ? "current" : ""}><span>{challenge ? <Check size={19} /> : <KeyRound size={18} />}</span><div><strong>{word("حساب مدیر", "Administrator account")}</strong><small>{word("نام کاربری و رمز عبور", "Username and password")}</small></div></li>
          <li className={challenge ? "current" : ""}><span><Fingerprint size={18} /></span><div><strong>{word("تأیید دومرحله‌ای", "Two-step verification")}</strong><small>{word("رمزساز، کلید عبور یا کد بازیابی", "Authenticator, passkey or recovery code")}</small></div></li>
        </ol>
      </aside>
    </div>
  </main>
}

const Secure = createContext<<T>(operation: () => Promise<T>) => Promise<T>>(operation => operation())
export const useSecure = () => useContext(Secure)

export function SecureProvider({ children }: { children: ReactNode }) {
  const word = useWording()
  const { totp_enabled } = useSession()
  const [open, setOpen] = useState(false)
  const [challenge, setChallenge] = useState<Challenge>()
  const pending = useRef<{ result: Promise<boolean>; finish?: (success: boolean) => void } | null>(null)
  useEffect(() => () => { pending.current?.finish?.(false) }, [])

  function done(success: boolean) {
    pending.current?.finish?.(success)
    pending.current = null
    setChallenge(undefined)
    setOpen(false)
  }
  async function secure<T>(operation: () => Promise<T>) {
    try { return await operation() } catch (error) {
      if (!(error instanceof ApiError && error.elevated)) throw error
      if (!pending.current) {
        let finish: ((success: boolean) => void) | undefined
        const result = new Promise<boolean>(resolve => { finish = resolve })
        pending.current = { result, finish }
        setOpen(true)
      }
      if (!await pending.current.result) throw new Error("تأیید هویت لغو شد.", { cause: error })
      return operation()
    }
  }
  async function finish(body: Model<"Answer">) {
    await read(api.POST(path("/auth/step-up/finish"), { body }))
    done(true)
  }
  return <Secure.Provider value={secure}>
    {children}
    {open && <Dialog title={word("تأیید دوبارهٔ هویت", "Confirm your identity")} onClose={() => done(false)}>
      {challenge ? <FactorForm challenge={challenge} back={() => setChallenge(undefined)} finish={finish} /> : <Credentials elevated offerCode={totp_enabled} onSubmit={async (password, _username, code) => {
        const result = await read(api.POST(path("/auth/step-up/start"), { body: { password } }))
        if (!("token" in result)) done(true)
        else if (code && result.factors.includes("totp")) await finish({ method: "totp", token: result.token, code })
        else setChallenge(result)
      }} />}
    </Dialog>}
  </Secure.Provider>
}
