import createClient from "openapi-fetch"
import type { components, paths } from "./schema"

export type Model<K extends keyof components["schemas"]> = components["schemas"][K]
export type Session = Model<"SessionOut">
export const api = createClient<paths>({ credentials: "same-origin" })
let csrf: string | undefined

export function rememberSession(session: Session | null) {
  csrf = session?.csrf_token
}

api.use({
  onRequest({ request }) {
    if (csrf && !["GET", "HEAD"].includes(request.method)) request.headers.set("X-CSRF-Token", csrf)
  },
})

export class ApiError extends Error {
  constructor(public status: number, public elevated: boolean) {
    super(elevated ? "برای انجام این کار دوباره هویت خود را تأیید کنید." : ({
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
  try { value = await result } catch { throw new ApiError(0, false) }
  const { data, error, response } = value
  if (!response.ok) {
    const detail = error && typeof error === "object" && "detail" in error ? error.detail : null
    throw new ApiError(response.status, detail === "Recent administrator authentication required.")
  }
  return data as NonNullable<T>
}

export const endpoint = "/api/admin"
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
