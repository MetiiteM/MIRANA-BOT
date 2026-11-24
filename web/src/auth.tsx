import { useQueryClient } from "@tanstack/react-query"
import { startAuthentication, type PublicKeyCredentialRequestOptionsJSON } from "@simplewebauthn/browser"
import { ArrowDownLeft, Check, Eye, EyeOff, Fingerprint, KeyRound, LockKeyhole, ShieldCheck } from "lucide-react"
import { createContext, useContext, useEffect, useId, useRef, useState, type ReactNode } from "react"
import { api, ApiError, path, read, rememberSession, type Model, type Session } from "./api/client"
import { digits, string } from "./format"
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
  return <div className="brand"><span className="brand-mark"><ArrowDownLeft size={23} strokeWidth={2.8} /></span><div><strong>میرانا</strong><small>پنل مدیریت</small></div></div>
}
const factorLabels = { totp: "برنامهٔ رمزساز", passkey: "کلید عبور", recovery: "کد بازیابی" }
type Challenge = Model<"ChallengeOut">

function Credentials({ onSubmit, elevated }: { onSubmit: (password: string, username: string) => Promise<void>; elevated: boolean }) {
  const [visible, setVisible] = useState(false)
  const passwordId = useId()
  return <Form action={elevated ? "ادامه" : "ادامهٔ ورود"} onSave={data => onSubmit(String(data.get("password")), string(data, "username"))}>
    {!elevated && <Field label="نام کاربری"><Input name="username" autoComplete="username" dir="ltr" required maxLength={64} /></Field>}
    <div className="field">
      <label htmlFor={passwordId}>رمز عبور</label>
      <span className="password-input"><Input id={passwordId} name="password" type={visible ? "text" : "password"} autoComplete="current-password" dir="ltr" required maxLength={128} />
        <Button variant="ghost" size="icon" aria-label={visible ? "پنهان‌کردن رمز" : "نمایش رمز"} onClick={() => setVisible(!visible)}>{visible ? <EyeOff size={18} /> : <Eye size={18} />}</Button>
      </span>
    </div>
  </Form>
}

function FactorForm({ challenge, finish, back }: { challenge: Challenge; finish: (answer: Model<"Answer">) => Promise<void>; back: () => void }) {
  const [method, setMethod] = useState<Model<"Factor">>(challenge.factors[0] ?? "totp")
  const code = useRef<HTMLInputElement>(null)
  useEffect(() => { code.current?.focus() }, [method])
  return <>
    <div className="factor-tabs" aria-label="روش تأیید هویت">
      {challenge.factors.map(item => <Button key={item} variant={method === item ? "primary" : "secondary"} aria-pressed={method === item} onClick={() => setMethod(item)}>{factorLabels[item]}</Button>)}
    </div>
    <Form key={method} action={method === "passkey" ? "استفاده از کلید عبور" : "تأیید و ادامه"} cancel={back} onSave={async data => {
      if (method === "passkey") {
        if (!challenge.public_key) throw new Error("کلید عبور برای این حساب در دسترس نیست.")
        const optionsJSON = challenge.public_key as unknown as PublicKeyCredentialRequestOptionsJSON
        const credential = await startAuthentication({ optionsJSON }).catch(() => { throw new Error("تأیید کلید عبور انجام نشد.") })
        await finish({ method, token: challenge.token, credential: credential as unknown as Model<"Answer">["credential"] })
      } else {
        const value = string(data, "code")
        const normalized = method === "totp" ? digits(value) : value
        if (method === "totp" && !/^\d{6}$/.test(normalized)) throw new Error("کد شش‌رقمی را وارد کنید.")
        await finish({ method, token: challenge.token, code: normalized })
      }
    }}>
      {method === "passkey" ? <p className="muted">دستگاه از شما می‌خواهد هویت خود را با کلید عبور تأیید کنید.</p> :
        <Field label={method === "totp" ? "کد شش‌رقمی" : "کد بازیابی"} hint={method === "totp" ? "کد فعلی را از برنامهٔ رمزساز بردارید." : "هر کد بازیابی یک‌بار قابل استفاده است."}>
          <Input ref={code} name="code" autoComplete="one-time-code" inputMode={method === "totp" ? "numeric" : "text"} dir="ltr" required maxLength={method === "totp" ? 6 : 32} />
        </Field>}
    </Form>
  </>
}

export function LoginPage() {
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
          <h1>{challenge ? "تأیید هویت" : "ورود به پنل مدیریت"}</h1>
          <p className="login-description">{challenge ? "روش تأیید هویت خود را انتخاب کنید." : "برای مدیریت ربات و اشتراک‌ها وارد حساب مدیر شوید."}</p>
          {challenge ? <FactorForm challenge={challenge} back={() => setChallenge(undefined)} finish={async body => {
            signedIn(await read(api.POST(path("/auth/login/finish"), { body })))
          }} /> : <Credentials elevated={false} onSubmit={async (password, username) => {
            const result = await read(api.POST(path("/auth/login/start"), { body: { password, username } }))
            if ("token" in result) setChallenge(result)
            else signedIn(result)
          }} />}
        </div>
        <p className="login-help">برای ساخت نخستین حساب مدیر از <code dir="ltr">botctl create-owner</code> استفاده کنید.</p>
      </div>
      <aside className="login-rail">
        <ShieldCheck size={35} strokeWidth={1.5} />
        <h2>امنیت ورود</h2>
        <p>برای حسابی که تأیید دومرحله‌ای دارد، پس از رمز عبور روش تأیید هویت را انتخاب کنید.</p>
        <ol>
          <li className={!challenge ? "current" : ""}><span>{challenge ? <Check size={19} /> : <KeyRound size={18} />}</span><div><strong>حساب مدیر</strong><small>نام کاربری و رمز عبور</small></div></li>
          <li className={challenge ? "current" : ""}><span><Fingerprint size={18} /></span><div><strong>تأیید دومرحله‌ای</strong><small>رمزساز، کلید عبور یا کد بازیابی</small></div></li>
        </ol>
      </aside>
    </div>
  </main>
}

const Secure = createContext<<T>(operation: () => Promise<T>) => Promise<T>>(operation => operation())
export const useSecure = () => useContext(Secure)

export function SecureProvider({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false)
  const [challenge, setChallenge] = useState<Challenge>()
  const pending = useRef<((result: boolean) => void) | null>(null)
  useEffect(() => () => { pending.current?.(false) }, [])

  function done(success: boolean) {
    pending.current?.(success)
    pending.current = null
    setChallenge(undefined)
    setOpen(false)
  }
  async function secure<T>(operation: () => Promise<T>) {
    try { return await operation() } catch (error) {
      if (!(error instanceof ApiError && error.elevated)) throw error
      if (pending.current) throw new Error("درخواست تأیید هویت دیگری باز است.", { cause: error })
      const confirmed = await new Promise<boolean>(resolve => {
        pending.current = resolve
        setOpen(true)
      })
      if (!confirmed) throw new Error("تأیید هویت لغو شد.", { cause: error })
      return operation()
    }
  }
  return <Secure.Provider value={secure}>
    {children}
    {open && <Dialog title="تأیید دوبارهٔ هویت" onClose={() => done(false)}>
      {challenge ? <FactorForm challenge={challenge} back={() => setChallenge(undefined)} finish={async body => {
        await read(api.POST(path("/auth/step-up/finish"), { body }))
        done(true)
      }} /> : <Credentials elevated onSubmit={async password => {
        const result = await read(api.POST(path("/auth/step-up/start"), { body: { password } }))
        if ("token" in result) setChallenge(result)
        else done(true)
      }} />}
    </Dialog>}
  </Secure.Provider>
}
