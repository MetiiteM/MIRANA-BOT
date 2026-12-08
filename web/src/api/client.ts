import createClient from "openapi-fetch"
import type { components, paths } from "./schema"

export type Model<K extends keyof components["schemas"]> = components["schemas"][K]
export type Session = Model<"SessionOut">
export const endpoint = "/api/admin"
const fromUrl = typeof window === "undefined" ? null : new URLSearchParams(window.location.search).get("bot")
export const selectedBot = fromUrl && /^[1-9][0-9]{4,15}$/.test(fromUrl) ? fromUrl : null
export const invalidBotSelection = fromUrl !== null && selectedBot === null

export function resource(name: string) {
  return selectedBot ? `${endpoint}/bots/${selectedBot}${name}` : `${endpoint}${name}`
}

export const api = createClient<paths>({ credentials: "same-origin" })
let csrf: string | undefined

export function rememberSession(session: Session | null) {
  csrf = session?.csrf_token
}

api.use({
  async onRequest({ request }) {
    if (csrf && !["GET", "HEAD"].includes(request.method)) request.headers.set("X-CSRF-Token", csrf)
    const url = new URL(request.url)
    const route = url.pathname.slice(endpoint.length)
    if (selectedBot && !route.startsWith("/storefronts") && !route.startsWith("/auth/login/")) {
      url.pathname = resource(route)
      return new Request(url, {
        method: request.method, headers: request.headers, signal: request.signal,
        credentials: request.credentials, body: request.body ? await request.arrayBuffer() : undefined,
      })
    }
  },
})

const requestErrors: ReadonlyMap<string, string> = new Map([
  ["card_invalid_number", "شمارهٔ کارت معتبر نیست. هر ۱۶ رقم را بررسی کنید."],
  ["card_duplicate", "این شماره کارت قبلاً در همین ربات ثبت شده است."],
  ["storefront_bad_token", "توکن یک ربات تلگرام دیگر را وارد کنید."],
  ["storefront_replacement_token", "توکن جدید باید متعلق به همین ربات تلگرام باشد."],
  ["storefront_invalid_name", "نام ربات را بررسی کنید."],
  ["storefront_identity_unverified", "تلگرام تغییر نام یا توکن را تأیید نکرد. اطلاعات و اتصال را بررسی کنید."],
  ["storefront_token_unverified", "تلگرام توکن ربات را تأیید نکرد. توکن و اتصال را بررسی کنید."],
  ["storefront_duplicate", "این ربات قبلاً اضافه شده است."],
  ["storefront_webhook_conflict", "این ربات هنوز وب‌هوک سرویس دیگری دارد. ابتدا اتصال قبلی را در همان سرویس قطع کنید."],
  ["storefront_webhook_origin", "ابتدا آدرس HTTPS پنل را برای دریافت وب‌هوک تنظیم کنید."],
  ["topic_not_configured", "برای این گزارش شناسهٔ گروه و تاپیک را ذخیره کنید."],
  ["topic_bot_not_configured", "ربات تلگرام روی سرور تنظیم نشده است."],
  ["catalog_destination_required", "برای فعال‌کردن پلن، دست‌کم یک مقصد آمادهٔ فروش لازم است."],
  ["catalog_location_unavailable", "یکی از موقعیت‌های انتخاب‌شده دیگر در دسترس نیست. فهرست موقعیت‌ها را تازه کنید و دوباره انتخاب کنید."],
  ["catalog_trial_price", "قیمت پلن آزمایشی باید صفر تومان باشد."],
  ["catalog_family_price_required", "پیش از فعال‌کردن پلن، قیمت فروش را وارد کنید."],
  ["catalog_inbound_mismatch", "اینباند انتخاب‌شده متعلق به این پنل نیست یا دیگر در فهرست آن وجود ندارد. اینباند را دوباره انتخاب کنید."],
  ["panel_invalid_name", "برای پنل یک نام وارد کنید."],
  ["panel_invalid_base_url", "نشانی پایهٔ پنل را با HTTPS و مسیر اختصاصی پنل وارد کنید. HTTP فقط برای تونل محلی روی همین دستگاه پذیرفته می‌شود."],
  ["panel_invalid_subscription_url", "نشانی پایهٔ اشتراک را با HTTP یا HTTPS وارد کنید. شناسهٔ انتهای لینک، پارامتر یا علامت # را بردارید."],
  ["panel_invalid_auth", "یکی از دو روش ورود را وارد کنید. یا نام کاربری و رمز عبور، یا مقدار کوکی نشست."],
  ["panel_invalid_session_cookie", "فقط مقدار کوکی 3x-ui را از مرورگر کپی کنید. فایل کوکی یا کل خط آن را وارد نکنید."],
  ["panel_invalid_totp_secret", "کلید راه‌اندازی رمزساز پنل را وارد کنید. اگر پنل رمزساز ندارد، این فیلد را خالی بگذارید."],
  ["panel_invalid_proxy_url", "نشانی پروکسی را به‌صورت HTTP، HTTPS یا SOCKS5، بدون مسیر یا پارامتر وارد کنید."],
  ["panel_name_exists", "این نام از قبل برای یک پنل ثبت شده است."],
  ["panel_connection_config", "تنظیمات اتصال این پنل معتبر نیست. نشانی پایه و روش ورود را بررسی کنید."],
  ["panel_connection_auth", "ورود به 3x-ui موفق نشد. مسیر اختصاصی پنل و اطلاعات ورود یا اعتبار کوکی را بررسی کنید."],
  ["panel_connection_unreachable", "میرانا به 3x-ui دسترسی پیدا نکرد. دامنه و پورت، گواهی HTTPS یا مسیر پروکسی را بررسی کنید."],
  ["panel_connection_response", "3x-ui پاسخ مورد انتظار را نداد. نشانی پایه و نسخهٔ پنل را بررسی کنید."],
])

export class ApiError extends Error {
  constructor(public status: number, detail?: unknown) {
    const message = typeof detail === "string" ? requestErrors.get(detail) : undefined
    super(message ?? ({
      400: "اطلاعات درخواست پذیرفته نشد.",
      401: "اطلاعات ورود، کد یا نشست معتبر نیست.",
      403: "مجوز انجام این کار را ندارید.",
      404: "این مورد در دسترس نیست.",
      409: "این عملیات با وضعیت فعلی سازگار نیست. اطلاعات را تازه کنید.",
      422: "مقادیر واردشده را بررسی کنید.",
      429: "تعداد تلاش‌ها زیاد است. کمی بعد دوباره تلاش کنید.",
      503: "این قابلیت در حال حاضر در دسترس نیست.",
    })[status] ?? "ارتباط با سرور یا انجام درخواست ناموفق بود.")
  }
}

export async function read<T>(result: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<NonNullable<T>> {
  let value
  try { value = await result } catch { throw new ApiError(0) }
  const { data, error, response } = value
  if (!response.ok) {
    const detail = error && typeof error === "object" && "detail" in error ? error.detail : null
    throw new ApiError(response.status, detail)
  }
  return data as NonNullable<T>
}

export function path<T extends string>(name: T): `/api/admin${T}` {
  return `${endpoint}${name}`
}

export async function currentSession(signal: AbortSignal) {
  try {
    const session = await read(api.GET(path("/auth/session"), { signal }))
    rememberSession(session)
    return session
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      rememberSession(null)
      return null
    }
    throw error
  }
}
