import { expect, test, type Page } from "@playwright/test"
import { createHmac } from "node:crypto"
import { mkdir } from "node:fs/promises"
import { join } from "node:path"
import { setTimeout as delay } from "node:timers/promises"

function totp(secret: string, at = Date.now()) {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
  const bits = [...secret].map(char => alphabet.indexOf(char).toString(2).padStart(5, "0")).join("")
  const key = Buffer.from((bits.match(/.{8}/g) ?? []).map(byte => parseInt(byte, 2)))
  const message = Buffer.alloc(8)
  message.writeBigUInt64BE(BigInt(Math.floor(at / 30_000)))
  const hash = createHmac("sha1", key).update(message).digest()
  const position = hash[hash.length - 1]! & 15
  return String((hash.readUInt32BE(position) & 0x7fff_ffff) % 1_000_000).padStart(6, "0")
}

const sizes = [
  [390, 844], [768, 1024], [1440, 900], [1920, 1080], [2560, 1080],
] as const

async function capture(page: Page, name: string) {
  const out = process.env.MIRANA_E2E_SCREENSHOTS
  if (out) {
    await mkdir(out, { recursive: true })
    await page.screenshot({ path: join(out, `${name}.png`), fullPage: true })
  }
}

async function navigate(page: Page, name: string, group: string) {
  const menu = page.getByRole("navigation", { name: "مسیرهای پنل" })
  const link = menu.getByRole("link", { name, exact: true })
  if (!await link.isVisible()) await menu.locator("summary").filter({ hasText: group }).click()
  await link.click()
}

test("local owner signs in with a password and enables two-step verification in the panel", async ({ page }) => {
  const password = process.env.MIRANA_E2E_PASSWORD
  if (!password) throw new Error("Run the isolated browser fixture from pytest.")
  const login = async () => {
    await page.getByLabel("نام کاربری").fill("browser-bootstrap")
    await page.getByLabel("رمز عبور", { exact: true }).fill(password)
    await page.getByRole("button", { name: "ادامهٔ ورود" }).click()
  }
  await page.goto("/")
  await login()
  await expect(page.getByRole("heading", { name: "نمای کلی", exact: true })).toBeVisible()
  await navigate(page, "امنیت حساب", "سیستم")
  await page.getByLabel("زبان رابط پنل").selectOption("en")
  await expect(page.getByRole("heading", { name: "Account settings", exact: true })).toBeVisible()
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr")
  await page.reload()
  await expect(page.getByLabel("Interface language")).toHaveValue("en")
  await capture(page, "account-preferences-en")
  await page.getByLabel("Interface language").selectOption("fa")
  await page.getByRole("button", { name: "فعال‌کردن رمزساز" }).click()
  await page.getByRole("button", { name: "ساخت کلید رمزساز" }).click()
  const elevated = page.getByRole("dialog", { name: "تأیید دوبارهٔ هویت" })
  await elevated.getByLabel("رمز عبور", { exact: true }).fill(password)
  await elevated.getByRole("button", { name: "ادامه", exact: true }).click()
  const enrollment = page.getByRole("dialog", { name: "فعال‌کردن برنامهٔ رمزساز" })
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(enrollment.getByRole("img", { name: "QR راه‌اندازی رمزساز" })).toBeVisible()
  await capture(page, "authenticator-qr-mobile")
  await enrollment.getByText("ورود دستی کلید", { exact: true }).click()
  const secret = (await enrollment.locator(".secret-value").innerText()).trim()
  const code = enrollment.getByLabel("کد شش‌رقمی", { exact: true })
  const submit = enrollment.getByRole("button", { name: "ثبت رمزساز" })
  const wrong = String((Number(totp(secret)) + 1) % 1_000_000).padStart(6, "0")
  await code.fill(wrong)
  await submit.click()
  await expect(enrollment.getByRole("alert")).toContainText("کد با این رمزساز هم‌خوانی ندارد")
  const remaining = 30_000 - (Date.now() % 30_000)
  if (remaining < 2_000) await delay(remaining + 150)
  const registeredAt = Date.now()
  await code.fill(totp(secret, registeredAt))
  await submit.click()
  await expect(page.getByRole("heading", { name: "ورود به پنل مدیریت" })).toBeVisible()
  await login()
  await expect(page.getByRole("heading", { name: "تأیید هویت", exact: true })).toBeVisible()
  const nextCode = 30_000 * (Math.floor(registeredAt / 30_000) + 1) + 150
  if (nextCode > Date.now()) await delay(nextCode - Date.now())
  await page.getByLabel("کد شش‌رقمی", { exact: true }).fill(totp(secret))
  await page.getByRole("button", { name: "تأیید و ادامه" }).click()
  await expect(page.getByRole("heading", { name: "امنیت حساب", exact: true })).toBeVisible()
})

test("admin signs in, reviews a private receipt and edits the bot main menu", async ({ page, context, baseURL }) => {
  const password = process.env.MIRANA_E2E_PASSWORD
  const secret = process.env.MIRANA_E2E_TOTP
  const recovery = process.env.MIRANA_E2E_RECOVERY
  const errors: string[] = []
  const external = new Set<string>()
  if (!baseURL || !password || !secret || !recovery) throw new Error("Run the isolated browser fixture from pytest.")
  page.on("pageerror", error => errors.push(error.message))
  page.on("console", message => {
    if (message.type() === "error" && /Content Security Policy|violates|strict MIME type/i.test(message.text())) errors.push(message.text())
  })
  page.on("request", request => {
    const url = new URL(request.url())
    if (url.origin !== baseURL) external.add(url.origin)
  })

  await test.step("password, authenticator and session cookie", async () => {
    const response = await page.goto("/")
    expect(response?.headers()["content-security-policy"]).toContain("default-src 'none';")
    await expect(page.getByRole("heading", { name: "ورود به پنل مدیریت" })).toBeVisible()
    await expect(page.locator("html")).toHaveAttribute("dir", "rtl")
    await page.getByLabel("نام کاربری").fill("browser-owner")
    await page.getByLabel("رمز عبور", { exact: true }).fill(password)
    await page.getByRole("button", { name: "ادامهٔ ورود" }).click()
    await expect(page.getByRole("heading", { name: "تأیید هویت", exact: true })).toBeVisible()
    const remaining = 30_000 - (Date.now() % 30_000)
    if (remaining < 2_000) await delay(remaining + 150)
    await page.getByLabel("کد شش‌رقمی").fill(totp(secret))
    await page.getByRole("button", { name: "تأیید و ادامه" }).click()
    await expect(page.getByRole("heading", { name: "نمای کلی" })).toBeVisible()
    const cookie = (await context.cookies()).find(item => item.name === "__Host-mirana_admin")
    expect(cookie?.httpOnly).toBe(true)
    expect(cookie?.secure).toBe(true)
    expect(cookie?.sameSite).toBe("Strict")
    await page.reload()
    await expect(page.getByRole("heading", { name: "نمای کلی" })).toBeVisible()
  })

  await test.step("responsive dashboard and dark mode", async () => {
    for (const [width, height] of sizes) {
      await page.setViewportSize({ width, height })
      await expect(page.getByRole("heading", { name: "نمای کلی" })).toBeVisible()
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width)
      await capture(page, `dashboard-${width}x${height}`)
    }
    await page.setViewportSize({ width: 390, height: 844 })
    await page.getByRole("button", { name: "باز کردن منوی پنل" }).click()
    await expect(page.getByRole("dialog")).toBeVisible()
    await page.keyboard.press("Escape")
    await expect(page.getByRole("dialog")).toHaveCount(0)
    await page.getByRole("button", { name: "حالت تیره" }).click()
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark")
    await capture(page, "dashboard-mobile-dark")
    await page.getByRole("button", { name: "حالت روشن" }).click()
    await page.setViewportSize({ width: 1440, height: 900 })
  })

  await test.step("open and approve authorized receipt", async () => {
    const imagePath = process.env.MIRANA_E2E_RECEIPT!
    expect((await page.request.get(imagePath)).headers()["cache-control"]).toBe("no-store")
    const anonymous = await context.browser()!.newContext()
    expect((await anonymous.request.get(new URL(imagePath, baseURL).href)).status()).toBe(401)
    await anonymous.close()
    await navigate(page, "پرداخت‌ها و رسیدها", "عملیات")
    await page.getByRole("button", { name: "مشاهدهٔ رسید" }).click()
    const dialog = page.getByRole("dialog")
    await expect(dialog.getByRole("img", { name: "تصویر رسید واریز" })).toBeVisible()
    await expect.poll(() => dialog.locator("img").evaluate(image => (image as HTMLImageElement).naturalWidth)).toBeGreaterThan(0)
    await expect(dialog.getByText("۵۰۰٬۰۰۱ ریال", { exact: true }).first()).toBeVisible()
    await expect(dialog.getByText(process.env.MIRANA_E2E_CARD_LAST4!, { exact: true })).toBeVisible()
    await capture(page, "receipt-review")
    await dialog.getByRole("button", { name: "تأیید رسید", exact: true }).click()
    await dialog.getByRole("button", { name: "ثبت تأیید رسید" }).click()
    await expect(dialog.getByText("تأیید شد", { exact: true })).toBeVisible()
    await dialog.getByRole("button", { name: "بستن" }).click()
  })

  await test.step("change a menu label, reorder, and verify preview", async () => {
    await navigate(page, "منوساز ربات", "مدیریت ربات")
    const preview = page.locator(".chat-buttons")
    const walletRow = preview.locator(".chat-button-row").filter({ hasText: "کیف پول" })
    await expect(walletRow.getByRole("button")).toHaveText(["💰 کیف پول"])
    await expect(preview.getByRole("button", { name: "🛒 خرید اشتراک", exact: true })).toHaveClass("chat-primary")
    await expect(page.locator(".chat-bubble strong")).toHaveText("🏠 منوی اصلی میرانا")
    await expect(preview.getByRole("button", { name: "اشتراک آزمایشی" })).toHaveCount(0)
    for (const [width, height] of sizes) {
      await page.setViewportSize({ width, height })
      await expect(walletRow.getByRole("button", { name: "کیف پول" })).toBeVisible()
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
      await capture(page, `menu-template-${width}`)
    }
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.getByRole("button", { name: "ویرایش کیف پول" }).click()
    await page.getByLabel("چیدمان دکمه").selectOption("single")
    await expect(walletRow.locator("button")).toHaveText(["💰 کیف پول"])
    await page.getByRole("button", { name: "ذخیره" }).click()
    await expect(page.getByRole("dialog")).toHaveCount(0)
    await expect(walletRow.getByRole("button")).toHaveText(["💰 کیف پول"])
    await page.getByRole("button", { name: "ویرایش کیف پول" }).click()
    await page.getByLabel("چیدمان دکمه").selectOption("paired")
    await page.getByRole("button", { name: "ذخیره" }).click()
    await expect(page.getByRole("dialog")).toHaveCount(0)
    await expect(walletRow.getByRole("button")).toHaveText(["📦 سرویس‌های من", "💰 کیف پول"])
    await page.getByRole("button", { name: "ویرایش خرید اشتراک" }).click()
    const name = "خرید از مرورگر آزمایشی"
    await page.getByLabel("برچسب فارسی").fill(name)
    await page.getByRole("button", { name: "ذخیره" }).click()
    await expect(page.getByRole("dialog")).toHaveCount(0)
    await expect(page.getByRole("button", { name: `🛒 ${name}`, exact: true })).toBeVisible()
    const buy = page.locator(".menu-list > li").filter({ hasText: name })
    const services = page.locator(".menu-list > li").filter({ hasText: "سرویس‌های من" })
    await buy.locator(".drag-handle").dragTo(services)
    await expect.poll(async () => (await page.locator(".menu-list > li").allTextContents()).findIndex(value => value.includes(name))).toBe(1)
    await capture(page, "bot-builder")
  })

  await test.step("display the real inbound identity and sell a plan in tomans", async () => {
    await navigate(page, "پنل‌های اتصال", "مدیریت ربات")
    const panel = page.getByRole("row").filter({ hasText: "پنل آزمایشی تهران" })
    await panel.getByRole("button", { name: "جزئیات" }).click()
    const panelDialog = page.getByRole("dialog")
    await panelDialog.getByRole("button", { name: "همگام‌سازی اینباندها" }).click()
    await panelDialog.getByRole("button", { name: "تأیید همگام‌سازی" }).click()
    const inbound = panelDialog.getByRole("row").filter({ hasText: "مسیر اصلی" })
    await expect(inbound.getByRole("cell", { name: "مسیر اصلی · 2053" })).toBeVisible()
    await expect(inbound.getByRole("cell", { name: "1", exact: true })).toBeVisible()
    await expect(panelDialog.getByRole("columnheader", { name: "شناسهٔ داخلی" })).toHaveCount(0)
    await capture(page, "panel-inbound-identity")
    await panelDialog.getByRole("button", { name: "بستن" }).click()

    await navigate(page, "موقعیت‌ها", "مدیریت ربات")
    await page.getByRole("button", { name: "افزودن موقعیت" }).click()
    const location = page.getByRole("dialog", { name: "افزودن موقعیت" })
    await location.getByLabel("نام موقعیت").fill("ایران آزمایشی")
    await location.getByLabel("پنل اتصال").selectOption({ label: "پنل آزمایشی تهران" })
    await location.getByLabel("اینباند", { exact: true }).selectOption({ label: "مسیر اصلی · 2053 · #1" })
    await location.getByRole("button", { name: "ذخیره", exact: true }).click()
    await expect(location).toHaveCount(0)
    await expect(page.getByRole("row").filter({ hasText: "ایران آزمایشی" }).getByText("مسیر اصلی · 2053")).toBeVisible()

    await navigate(page, "پلن‌ها", "مدیریت ربات")
    await page.getByRole("button", { name: "افزودن پلن" }).click()
    const dialog = page.getByRole("dialog", { name: "افزودن پلن" })
    await dialog.getByLabel("نام پلن").fill("پلن تست مرورگر")
    await dialog.getByLabel("قیمت به تومان").fill("۵۰٬۰۰۰")
    await dialog.getByLabel("حجم به گیگابایت").fill("۰٫۵")
    const destination = dialog.getByRole("checkbox", { name: /ایران آزمایشی.*پنل آزمایشی تهران/ })
    await destination.check()
    const save = dialog.getByRole("button", { name: "ذخیره", exact: true })
    const trial = dialog.getByRole("checkbox", { name: "پلن آزمایشی" })
    await trial.check()
    await save.click()
    await expect(dialog.getByRole("alert")).toHaveText("قیمت پلن آزمایشی باید صفر تومان باشد.")
    await expect(dialog.getByLabel("قیمت به تومان")).toHaveValue("۵۰٬۰۰۰")
    await trial.uncheck()
    for (const [width, height] of sizes) {
      await page.setViewportSize({ width, height })
      await expect(dialog.getByLabel("قیمت به تومان")).toBeVisible()
      expect(await dialog.evaluate(element => element.scrollWidth)).toBeLessThanOrEqual(width)
      await capture(page, `plan-destination-${width}x${height}`)
    }
    await save.click()
    const entry = page.getByRole("row").filter({ hasText: "پلن تست مرورگر" })
    await expect(entry.getByText("۵۰٬۰۰۰ تومان")).toBeVisible()
    await expect(entry.getByText("مسیر اصلی · 2053")).toBeVisible()
    await expect(entry.getByText("#1", { exact: true })).toBeVisible()
    await entry.getByRole("button", { name: "ویرایش" }).click()
    await expect(page.getByLabel("قیمت به تومان")).toHaveValue("50000")
    await expect(page.getByRole("dialog").getByRole("checkbox", { name: /ایران آزمایشی/ })).toBeChecked()
    await page.getByRole("dialog").getByRole("button", { name: "بستن" }).click()
    await page.setViewportSize({ width: 1440, height: 900 })
  })

  await test.step("authorized pages load their data", async () => {
    const routes = [
      ["orders", "سفارش‌ها"], ["services", "سرویس‌ها"], ["users", "کاربران"],
      ["plans", "پلن‌ها"], ["locations", "موقعیت‌ها"], ["panels", "پنل‌های اتصال"],
      ["settings", "تنظیمات ربات"], ["cards", "کارت‌های بانکی"], ["jobs", "صف کارها"],
      ["audit", "گزارش تغییرات"], ["admins", "مدیران"], ["roles", "نقش‌ها و دسترسی‌ها"],
      ["broadcasts", "ارسال گروهی"], ["backups", "نسخه‌های پشتیبان"],
    ] as const
    for (const [resource, title] of routes) {
      await page.goto(`/#/${resource}`)
      expect((await page.request.get(`/api/admin/${resource}`)).status()).toBe(200)
      await expect(page.getByRole("heading", { name: title, level: 1 })).toBeVisible()
    }
  })
  await test.step("operations reports and ticket reply", async () => {
    await navigate(page, "وضعیت عملیات", "سیستم")
    await expect(page.getByRole("heading", { name: "پایش پنل‌ها" })).toBeVisible()
    await capture(page, "operations-desktop")
    await navigate(page, "تیکت‌های پشتیبانی", "عملیات")
    await page.getByRole("button", { name: "گفت‌وگو" }).click()
    const dialog = page.getByRole("dialog")
    await expect(dialog.getByText("Synthetic support thread")).toBeVisible()
    await dialog.getByLabel("پاسخ به کاربر").fill("Synthetic reply from the admin panel")
    await dialog.getByRole("button", { name: "ارسال پاسخ" }).click()
    await expect(dialog.getByText("Synthetic reply from the admin panel")).toBeVisible()
    await page.setViewportSize({ width: 390, height: 844 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390)
    await capture(page, "support-thread-mobile")
    await dialog.getByRole("button", { name: "بستن", exact: true }).click()
    await page.setViewportSize({ width: 1440, height: 900 })
  })

  await test.step("re-authenticate, enroll a Passkey, and sign in with it", async () => {
    const cdp = await context.newCDPSession(page)
    await cdp.send("WebAuthn.enable")
    await cdp.send("WebAuthn.addVirtualAuthenticator", { options: {
      protocol: "ctap2", transport: "internal", hasResidentKey: true, hasUserVerification: true,
      automaticPresenceSimulation: true, isUserVerified: true,
    } })
    await navigate(page, "امنیت حساب", "سیستم")
    await expect(page.getByText("نشست فعلی", { exact: true })).toBeVisible()
    await page.getByRole("button", { name: "افزودن کلید" }).click()
    await page.getByLabel("نام کلید").fill("کلید آزمایشی مرورگر")
    await page.getByRole("button", { name: "ثبت کلید در دستگاه" }).click()
    const elevated = page.getByRole("dialog", { name: "تأیید دوبارهٔ هویت" })
    await elevated.getByLabel("رمز عبور", { exact: true }).fill(password)
    await elevated.getByRole("button", { name: "ادامه", exact: true }).click()
    await elevated.getByRole("button", { name: "کد بازیابی", exact: true }).click()
    await elevated.getByLabel("کد بازیابی", { exact: true }).fill(recovery)
    await elevated.getByRole("button", { name: "تأیید و ادامه" }).click()
    await expect(page.getByText("کلید آزمایشی مرورگر")).toBeVisible({ timeout: 15_000 })
    for (const [width, height] of [[390, 844], [1440, 900]] as const) {
      await page.setViewportSize({ width, height })
      await expect(page.getByRole("heading", { name: "مدیریت در تلگرام" })).toBeVisible()
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width)
      await capture(page, `telegram-access-${width}`)
    }
    await page.getByRole("button", { name: "ساخت کد ورود", exact: true }).click()
    const telegram = page.getByRole("dialog", { name: "ورود به مدیریت تلگرام" })
    await telegram.getByRole("button", { name: "ساخت کد ورود", exact: true }).click()
    await expect(telegram.locator("code")).toHaveText(/^\/admin [A-Za-z0-9_-]{32}$/)
    await telegram.getByRole("button", { name: "بستن", exact: true }).last().click()
    await page.getByRole("button", { name: "قطع دسترسی", exact: true }).click()
    await page.getByRole("dialog", { name: "قطع دسترسی تلگرام" }).getByRole("button", { name: "قطع دسترسی", exact: true }).click()
    await expect(page.getByRole("button", { name: "قطع دسترسی", exact: true })).toHaveCount(0)
    await navigate(page, "تنظیمات ربات", "مدیریت ربات")
    const topics = page.getByRole("row").filter({ hasText: "تاپیک‌های گزارش تلگرام" })
    await topics.getByRole("button", { name: "ویرایش" }).click()
    const topicDialog = page.getByRole("dialog", { name: "تاپیک‌های گزارش تلگرام" })
    const sales = topicDialog.getByRole("group", { name: "خرید و تمدید" })
    await sales.getByLabel("شناسهٔ گروه").fill("-1001234567890")
    for (const [width, height] of sizes) {
      await page.setViewportSize({ width, height })
      await expect(sales.getByLabel("شناسهٔ تاپیک")).toBeVisible()
      expect(await topicDialog.evaluate(dialog => dialog.scrollWidth)).toBeLessThanOrEqual(width)
      await capture(page, `topic-settings-${width}`)
    }
    await page.setViewportSize({ width: 1440, height: 900 })
    await topicDialog.getByRole("button", { name: "ذخیره" }).click()
    await expect(topicDialog.getByText("برای «خرید و تمدید» شناسهٔ گروه و تاپیک را وارد کنید.")).toBeVisible()
    await sales.getByLabel("شناسهٔ تاپیک").fill("۴۲")
    await topicDialog.getByRole("button", { name: "ذخیره" }).click()
    await expect(topicDialog).toHaveCount(0)
    await expect(topics.getByText("خرید و تمدید", { exact: true })).toBeVisible()
    await navigate(page, "بازاریابی و تخفیف", "مدیریت ربات")
    await page.getByRole("button", { name: "کد جدید" }).click()
    const discount = page.getByRole("dialog", { name: "ساخت کد تخفیف" })
    await discount.getByLabel("کد", { exact: true }).fill("E2E-MIRANA")
    await discount.getByLabel("درصد تخفیف").fill("۲۰")
    await discount.getByLabel("ویژهٔ اولین خرید").check()
    await discount.getByRole("button", { name: "ذخیره" }).click()
    await expect(discount).toHaveCount(0)
    await expect(page.getByText("E2E-MIRANA", { exact: true })).toBeVisible()
    await page.getByRole("button", { name: "تنظیمات کمپین" }).click()
    const policy = page.getByRole("dialog", { name: "پیشنهاد خوشامد، معرفی و عضویت" })
    await policy.getByLabel("کد خودکار اولین خرید").fill("E2E-MIRANA")
    await policy.getByLabel("پاداش معرفی", { exact: true }).selectOption("days")
    await policy.getByRole("button", { name: "ذخیره" }).click()
    await expect(policy).toHaveCount(0)
    await expect(page.getByText("روز هدیه", { exact: true })).toBeVisible()
    for (const [width, height] of sizes) {
      await page.setViewportSize({ width, height })
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
      const editCoupon = page.getByRole("row").filter({ hasText: "E2E-MIRANA" }).getByRole("button", { name: "ویرایش" })
      await editCoupon.scrollIntoViewIfNeeded()
      await expect(editCoupon).toBeInViewport({ ratio: 1 })
      await capture(page, `marketing-${width}`)
    }
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.getByRole("button", { name: "خروج از حساب" }).click()
    await expect(page.getByRole("heading", { name: "ورود به پنل مدیریت" })).toBeVisible()
    await page.getByLabel("نام کاربری").fill("browser-owner")
    await page.getByLabel("رمز عبور", { exact: true }).fill(password)
    await page.getByRole("button", { name: "ادامهٔ ورود" }).click()
    await page.getByRole("button", { name: "کلید عبور", exact: true }).click()
    await page.getByRole("button", { name: "استفاده از کلید عبور" }).click()
    await navigate(page, "امنیت حساب", "سیستم")
    await expect(page.getByText("نشست فعلی", { exact: true })).toBeVisible({ timeout: 15_000 })
    await page.getByRole("button", { name: "خروج از حساب" }).click()
    await expect(page.getByRole("heading", { name: "ورود به پنل مدیریت" })).toBeVisible()
  })
  expect(external.size).toBe(0)
  expect(errors).toEqual([])
})
