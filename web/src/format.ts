const number = new Intl.NumberFormat("fa-IR")
const jalali = new Intl.DateTimeFormat("fa-IR-u-ca-persian", {
  timeZone: "Asia/Tehran", dateStyle: "medium", timeStyle: "short",
})

export function num(value: number) { return number.format(value) }
export function money(value: number) { return `${num(value)} ریال` }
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
export function string(data: FormData, key: string) { return String(data.get(key) ?? "").trim() }
export function bytes(value: number | null) {
  return value === null ? "نامحدود" : `${num(value / 1024 ** 3)} گیگابایت`
}

const labels: Record<string, string> = {
  active: "فعال", disabled: "غیرفعال", blocked: "مسدود", healthy: "سالم",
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
