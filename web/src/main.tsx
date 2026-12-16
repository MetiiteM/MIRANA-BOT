import { QueryCache, QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query"
import { Activity, CircleDollarSign, ClipboardList, CreditCard, HardDrive, LayoutDashboard, LifeBuoy, ListTree, LogOut, MapPin, Megaphone, Menu, Moon, Package, ReceiptText, Send, Server, Settings2, ShieldCheck, Sun, UserCog, UsersRound, type LucideIcon } from "lucide-react"
import { StrictMode, useEffect, useState, type ComponentType } from "react"
import { createRoot } from "react-dom/client"
import { HashRouter, NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom"
import "@fontsource-variable/vazirmatn"
import { Backups, Broadcasts, OperationsCenter, Tickets } from "./AdminOperations"
import { api, ApiError, currentSession, invalidBotSelection, path, read, rememberSession, resource, selectedBot, type Session } from "./api/client"
import { Brand, can, LoginPage, sessionKey, SessionProvider } from "./auth"
import { BotBuilder } from "./BotBuilder"
import { Cards, Locations, Panels, Plans } from "./Catalog"
import { label } from "./format"
import { Marketing, OperatorArea, Operators } from "./Marketing"
import { Dashboard, Orders, Services, Users } from "./Operations"
import { Payments } from "./Payments"
import { Preferences, usePreferences, useWording, type InterfaceLanguage, type InterfaceTheme } from "./preferences"
import { Admins, Roles, Security, TelegramManagement } from "./Security"
import { BotSelector, openBot, Storefronts } from "./Storefronts"
import { Audit, Jobs, Settings } from "./System"
import { Button, Dialog, ErrorNote, Loading, PageHeader } from "./ui"
import "./style.css"

async function endSession() {
  await queryClient.cancelQueries()
  rememberSession(null)
  queryClient.setQueryData(sessionKey, null)
}

const queryClient = new QueryClient({
  queryCache: new QueryCache({
    onError: error => {
      if (error instanceof ApiError && error.status === 401) void endSession()
    },
  }),
  defaultOptions: { queries: {
    staleTime: 15_000,
    retry: (failures, error) => failures < 1 && (!(error instanceof ApiError) || error.status === 0 || error.status >= 500),
  } },
})

interface Destination { href: string; title: string; permissions: string[]; icon: LucideIcon; View: ComponentType; operatorOnly?: boolean; excludeOperator?: boolean; ownerOnly?: boolean; installation?: boolean }
const available = (link: Destination, session: Session) =>
  (!link.ownerOnly || session.role === "owner") && (!link.installation || !selectedBot) &&
  (!link.operatorOnly || session.role === "operator") && (!link.excludeOperator || session.role !== "operator") && (!link.permissions.length || can(session, ...link.permissions))
const groups: { title: string; links: Destination[] }[] = [
  { title: "عملیات", links: [
    { href: "/", title: "نمای کلی", permissions: ["dashboard.read"], icon: LayoutDashboard, View: Dashboard },
    { href: "/orders", title: "سفارش‌ها", permissions: ["orders.read"], icon: ClipboardList, View: Orders },
    { href: "/services", title: "سرویس‌ها", permissions: ["services.read"], icon: Server, View: Services },
    { href: "/payments", title: "پرداخت‌ها و رسیدها", permissions: ["payments.read"], icon: ReceiptText, View: Payments },
    { href: "/users", title: "کاربران", permissions: ["users.read"], icon: UsersRound, View: Users },
    { href: "/tickets", title: "تیکت‌های پشتیبانی", permissions: ["support.write"], icon: LifeBuoy, View: Tickets },
  ] },
  { title: "مدیریت ربات", links: [
    { href: "/storefronts", title: "ربات‌های فروش", permissions: [], icon: Server, View: Storefronts, ownerOnly: true, installation: true },
    { href: "/plans", title: "پلن‌ها", permissions: ["catalog.read", "catalog.write"], icon: Package, View: Plans },
    { href: "/locations", title: "موقعیت‌ها", permissions: ["catalog.read", "catalog.write"], icon: MapPin, View: Locations },
    { href: "/panels", title: "پنل‌های اتصال", permissions: ["panels.read", "panels.write"], icon: Server, View: Panels },
    { href: "/builder", title: "منوساز ربات", permissions: ["menus.read", "menus.write"], icon: ListTree, View: BotBuilder },
    { href: "/settings", title: "تنظیمات ربات", permissions: ["settings.read"], icon: Settings2, View: Settings },
    { href: "/telegram", title: "مدیریت در تلگرام", permissions: ["settings.read", "dashboard.read", "payments.read", "menus.read", "users.read", "orders.read", "jobs.read", "catalog.read", "catalog.write"], icon: Send, View: TelegramManagement, excludeOperator: true },
    { href: "/cards", title: "کارت‌های بانکی", permissions: ["cards.read"], icon: CreditCard, View: Cards },
    { href: "/broadcasts", title: "ارسال گروهی", permissions: ["broadcasts.read"], icon: Megaphone, View: Broadcasts },
    { href: "/marketing", title: "بازاریابی و تخفیف", permissions: ["marketing.read", "operator.scoped"], icon: CircleDollarSign, View: Marketing },
    { href: "/operator", title: "مشتریان من", permissions: ["operator.scoped"], icon: UsersRound, View: OperatorArea, operatorOnly: true },
  ] },
  { title: "سیستم", links: [
    { href: "/operations", title: "وضعیت عملیات", permissions: ["dashboard.read", "jobs.read"], icon: Activity, View: OperationsCenter },
    { href: "/backups", title: "نسخه‌های پشتیبان", permissions: ["backups.read"], icon: HardDrive, View: Backups },
    { href: "/jobs", title: "صف کارها", permissions: ["jobs.read"], icon: Activity, View: Jobs },
    { href: "/audit", title: "گزارش تغییرات", permissions: ["audit.read"], icon: CircleDollarSign, View: Audit },
    { href: "/admins", title: "مدیران", permissions: ["admins.read"], icon: UserCog, View: Admins, installation: true },
    { href: "/operators", title: "اپراتورها", permissions: ["admins.read"], icon: UserCog, View: Operators, installation: true },
    { href: "/roles", title: "نقش‌ها و دسترسی‌ها", permissions: ["roles.read"], icon: ShieldCheck, View: Roles, installation: true },
    { href: "/security", title: "امنیت حساب", permissions: [], icon: ShieldCheck, View: Security },
  ] },
]

const englishDestinations: Record<string, string> = {
  "/": "Overview", "/orders": "Orders", "/services": "Subscriptions", "/payments": "Payments and receipts",
  "/users": "Customers", "/tickets": "Support tickets", "/plans": "Plans", "/locations": "Locations",
  "/panels": "Connection panels", "/builder": "Bot menu editor", "/settings": "Bot settings", "/telegram": "Telegram administration",
  "/cards": "Bank cards", "/broadcasts": "Broadcasts", "/marketing": "Marketing and discounts",
  "/operator": "My customers", "/operations": "Operations status", "/backups": "Backups", "/jobs": "Jobs",
  "/audit": "Audit log", "/admins": "Administrators", "/operators": "Operators",
  "/roles": "Roles and permissions", "/security": "Account settings", "/storefronts": "Sales bots",
}
const englishGroups = ["Operations", "Bot management", "System"]

function ThemeButton({ dark, toggle }: { dark: boolean; toggle: () => void }) {
  const word = useWording()
  return <Button variant="secondary" size="icon" aria-label={dark ? word("حالت روشن", "Light mode") : word("حالت تیره", "Dark mode")} onClick={toggle}>{dark ? <Sun size={19} /> : <Moon size={19} />}</Button>
}

function Navigation({ session, close }: { session: Session; close?: () => void }) {
  const word = useWording()
  const { pathname } = useLocation()
  return <nav className="navigation" aria-label={word("مسیرهای پنل", "Admin navigation")}>
    {groups.map((group, index) => {
      const links = group.links.filter(link => available(link, session))
      return links.length ? <details className="nav-group" key={group.title} open={links.some(link => link.href === pathname)}>
        <summary>{word(group.title, englishGroups[index])}</summary>
        <div>{links.map(({ href, title, icon: Icon }) => <NavLink key={href} to={href} end={href === "/"} onClick={close}><Icon size={19} /><span>{word(title, englishDestinations[href])}</span></NavLink>)}</div>
      </details> : null
    })}
  </nav>
}

function Workspace({ session, dark, toggle }: { session: Session; dark: boolean; toggle: () => void }) {
  const word = useWording()
  const { language } = usePreferences()
  const [menu, setMenu] = useState(false)
  const [logoutError, setLogoutError] = useState<unknown>()
  const [loggingOut, setLoggingOut] = useState(false)
  const route = useLocation()
  const links = groups.flatMap(group => group.links)
  const visible = links.filter(link => available(link, session))
  const current = visible.find(link => link.href === route.pathname)
  const watchEvents = can(session, "payments.review", "jobs.read")
  useEffect(() => {
    if (!watchEvents) return
    const stream = new EventSource(resource("/events"))
    stream.addEventListener("receipt", () => {
      void queryClient.invalidateQueries({ queryKey: ["payments"] })
      void queryClient.invalidateQueries({ queryKey: ["dashboard"] })
    })
    stream.addEventListener("alert", () => {
      void queryClient.invalidateQueries({ queryKey: ["jobs"] })
      void queryClient.invalidateQueries({ queryKey: ["dashboard"] })
      void queryClient.invalidateQueries({ queryKey: ["operations"] })
    })
    return () => stream.close()
  }, [watchEvents])
  async function logout() {
    setLoggingOut(true)
    setLogoutError(null)
    try {
      await read(api.POST(path("/auth/logout")))
      await endSession()
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        await endSession()
      } else setLogoutError(error)
    } finally { setLoggingOut(false) }
  }
  return <SessionProvider value={session}>
    <div className="workspace">
      <a className="skip-link" href="#main-content">{word("پرش به محتوای اصلی", "Skip to main content")}</a>
      <aside className="sidebar"><Brand /><Navigation session={session} /></aside>
      <div className="workspace-main">
        <header className="topbar">
          <div className="topbar-title">
            <Button className="mobile-menu" size="icon" variant="secondary" aria-label={word("باز کردن منوی پنل", "Open admin menu")} aria-expanded={menu} onClick={() => setMenu(true)}><Menu size={22} /></Button>
            <span>{current ? word(current.title, englishDestinations[current.href]) : word("پنل مدیریت میر‌انا", "Mirana administration")}</span>
          </div>
          <div className="topbar-actions">
            {session.role === "owner" && <BotSelector />}
            <div className="account"><span>{session.username.slice(0, 2).toUpperCase()}</span><div><bdi>{session.username}</bdi><small>{label(session.role)}</small></div></div>
            <ThemeButton dark={dark} toggle={toggle} />
            <Button title={word("خروج از حساب", "Sign out")} aria-label={word("خروج از حساب", "Sign out")} size="icon" variant="secondary" disabled={loggingOut} onClick={() => void logout()}><LogOut size={18} /></Button>
          </div>
        </header>
        <main className="workspace-content" id="main-content">
          <ErrorNote error={logoutError} />
          <Routes>
            {visible.map(({ href, View }) => <Route key={href} path={href} element={language === "en" && !["/security", "/settings", "/telegram", "/storefronts"].includes(href)
              ? <div className="page-content" lang="fa" dir="rtl"><View /></div> : <View />} />)}
            {!visible.some(link => link.href === "/") && <Route path="/" element={<Navigate to={visible[0]?.href ?? "/security"} replace />} />}
            <Route path="*" element={<PageHeader title="صفحه در دسترس نیست" description="از منوی پنل یکی از صفحه‌های مجاز را انتخاب کنید." />} />
          </Routes>
        </main>
      </div>
      {menu && <Dialog title={word("منوی پنل", "Admin menu")} onClose={() => setMenu(false)}><div className="drawer-nav"><Navigation session={session} close={() => setMenu(false)} /></div></Dialog>}
    </div>
  </SessionProvider>
}
function App() {
  const [language, changeLanguage] = useState<InterfaceLanguage>(() => localStorage.getItem("mirana-language") === "en" ? "en" : "fa")
  const [theme, changeTheme] = useState<InterfaceTheme>(() => {
    const saved = localStorage.getItem("mirana-theme")
    return saved === "dark" || saved === "light" ? saved : "system"
  })
  const [systemDark, setSystemDark] = useState(() => matchMedia("(prefers-color-scheme: dark)").matches)
  useEffect(() => {
    const media = matchMedia("(prefers-color-scheme: dark)")
    const update = () => setSystemDark(media.matches)
    media.addEventListener("change", update)
    return () => media.removeEventListener("change", update)
  }, [])
  const dark = theme === "dark" || (theme === "system" && systemDark)
  useEffect(() => { document.documentElement.dataset.theme = dark ? "dark" : "light" }, [dark])
  useEffect(() => {
    document.documentElement.lang = language
    document.documentElement.dir = language === "fa" ? "rtl" : "ltr"
  }, [language])
  function setLanguage(value: InterfaceLanguage) {
    localStorage.setItem("mirana-language", value)
    changeLanguage(value)
  }
  function setTheme(value: InterfaceTheme) {
    localStorage.setItem("mirana-theme", value)
    changeTheme(value)
  }
  function toggle() { setTheme(dark ? "light" : "dark") }
  const session = useQuery({ queryKey: sessionKey, queryFn: ({ signal }) => currentSession(signal), enabled: !invalidBotSelection })
  useEffect(() => {
    if (session.data === null) queryClient.removeQueries({ predicate: query => query.queryKey[0] !== "session" })
  }, [session.data])
  if (invalidBotSelection) return <main className="boot">
    <ErrorNote error={new Error(language === "en" ? "Invalid bot selection." : "شناسهٔ ربات نامعتبر است.")} />
    <Button variant="secondary" onClick={() => openBot()}>{language === "en" ? "Main bot" : "ربات اصلی"}</Button>
  </main>
  if (session.isPending) return <main className="boot"><Loading /></main>
  if (session.isError && !session.data) return <main className="boot"><ErrorNote error={session.error} />
    {selectedBot && <Button variant="secondary" onClick={() => openBot()}>{language === "en" ? "Main bot" : "ربات اصلی"}</Button>}
    <Button onClick={() => void session.refetch()}>تلاش دوباره</Button></main>
  return <Preferences.Provider value={{ language, theme, setLanguage, setTheme }}>
    {session.data ? <Workspace session={session.data} dark={dark} toggle={toggle} /> :
      <><div className="public-theme"><ThemeButton dark={dark} toggle={toggle} /></div><LoginPage /></>}
  </Preferences.Provider>
}

createRoot(document.getElementById("root")!).render(
  <StrictMode><QueryClientProvider client={queryClient}><HashRouter><App /></HashRouter></QueryClientProvider></StrictMode>,
)
