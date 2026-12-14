const number = new Intl.NumberFormat("fa-IR")
const jalali = new Intl.DateTimeFormat("fa-IR-u-ca-persian", {
  timeZone: "Asia/Tehran", dateStyle: "medium", timeStyle: "short",
})

export function num(value: number) { return number.format(value) }
export function money(value: number) { return `${num(value)} ریال` }
export function tomanInput(rials = 0) {
  if (!Number.isSafeInteger(rials) || rials < 0) return ""
  const fraction = rials % 10
  const whole = (rials - fraction) / 10
  return fraction ? `${whole}.${fraction}` : String(whole)
}
export function toman(rials: number) {
  const input = tomanInput(rials)
  if (!input) return "—"
  const [whole, fraction] = input.split(".")
  return `${num(Number(whole))}${fraction ? `٫${num(Number(fraction))}` : ""} تومان`
}
export function rialsFromToman(value: FormDataEntryValue | null) {
  const text = digits(String(value ?? "")).trim().replaceAll("٬", ",").replace("٫", ".")
  const match = /^(\d+|\d{1,3}(?:,\d{3})+)(?:\.(\d))?$/.exec(text)
  const whole = match?.[1]
  const rials = whole === undefined ? NaN : Number(whole.replaceAll(",", "") + (match?.[2] ?? "0"))
  if (!Number.isSafeInteger(rials)) throw new Error("مبلغ را به تومان با حداکثر یک رقم اعشار وارد کنید.")
  return rials
}
export function date(value?: string | null) {
  const instant = value ? Date.parse(value) : NaN
  return Number.isNaN(instant) ? "—" : jalali.format(instant)
}
export function digits(value: string) {
  return value.replace(/[۰-۹٠-٩]/g, char => String(char.charCodeAt(0) & 15))
}
export function integer(value: FormDataEntryValue | null) {
  const input = digits(String(value ?? "")).trim()
  if (!/^-?\d+$/.test(input) || !Number.isSafeInteger(Number(input))) throw new Error("یک عدد صحیح معتبر وارد کنید.")
  return Number(input)
}
export function optionalInteger(value: FormDataEntryValue | null) {
  return String(value ?? "").trim() ? integer(value) : null
}
const bytesPerGigabyte = 1024 ** 3
export function quotaBytes(value: FormDataEntryValue | null) {
  const input = digits(String(value ?? "")).trim().replace("٫", ".")
  if (!input) return null
  const count = Math.round(Number(input) * bytesPerGigabyte)
  if (!/^(?:\d+(?:\.\d+)?|\.\d+)$/.test(input) || !Number.isSafeInteger(count) || count <= 0) {
    throw new Error("حجم را به گیگابایت و به شکل یک عدد مثبت وارد کنید.")
  }
  return count
}
export function quotaInput(bytes: number | null | undefined) {
  if (bytes == null) return ""
  const gigabytes = bytes / bytesPerGigabyte
  for (let places = 0; places <= 10; places++) {
    const value = gigabytes.toFixed(places)
    if (Math.round(Number(value) * bytesPerGigabyte) === bytes) return value
  }
  return String(gigabytes)
}
export function string(data: FormData, key: string) { return String(data.get(key) ?? "").trim() }
export function linkDelivery(data: FormData) {
  const value = data.get("link_delivery")
  return value === "config" || value === "subscription" ? value : null
}
export function bytes(value: number | null) {
  return value === null ? "نامحدود" : `${num(value / bytesPerGigabyte)} گیگابایت`
}

const labels: Record<string, string> = {
  active: "فعال", disabled: "غیرفعال", blocked: "مسدود", healthy: "سالم",
  degraded: "اختلال", unconfigured: "تنظیم‌نشده",
  down: "قطع", unknown: "بررسی نشده", open: "باز", closed: "بسته",
  scheduled: "زمان‌بندی‌شده", sending: "در حال ارسال",
  needs_review: "در انتظار بررسی", verifying: "در حال بررسی تصویر", auto_approved: "تأیید خودکار", wallet_topup: "شارژ کیف پول", order: "پرداخت سفارش",
  pending: "در انتظار", awaiting_payment: "در انتظار پرداخت", awaiting_receipt: "در انتظار رسید",
  pending_review: "در انتظار بررسی", manual_review: "بررسی دستی", receipt_submitted: "رسید بارگذاری شده",
  captured: "دریافت شد", paid: "پرداخت شد", approved: "تأیید شد", rejected: "رد شد", succeeded: "موفق",
  completed: "تکمیل شد", done: "انجام شد", failed: "ناموفق", expired: "منقضی",
  canceled: "لغو شد", cancelled: "لغو شد", refunded: "بازگشت داده شد",
  dead_letter: "تلاش‌ها تمام شد", running: "در حال اجرا", queued: "در صف", retry: "تلاش مجدد",
  new: "خرید", purchase: "خرید", renewal: "تمدید", trial: "آزمایشی", topup: "شارژ کیف پول",
  provisioned: "ساخته شد", provisioning: "در حال ساخت", suspended: "تعلیق", deleted: "حذف شد",
  owner: "مالک", admin: "مدیر", operator: "اپراتور", reviewer: "بررسی‌کننده", pending_ocr: "در صف پردازش تصویر",
}

export function label(value?: string | null) { return value ? labels[value] ?? value : "—" }
