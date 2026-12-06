import { useQuery, useQueryClient } from "@tanstack/react-query"
import { CheckCheck, ImageOff } from "lucide-react"
import { useState } from "react"
import { api, path, read, resource, type Model } from "./api/client"
import { can, useSecure, useSession } from "./auth"
import { date, money, num, string } from "./format"
import { EditButton, Listing } from "./Lists"
import { StateFilter } from "./Operations"
import { Button, Check, Details, Dialog, Empty, ErrorNote, Field, Form, Input, Loading, PageHeader, Pager, Section, Select, Status, usePagination } from "./ui"

const reviewStates = ["needs_review", "receipt_submitted"]
const reasons: Record<Model<"Rejection">, string> = { mismatch: "مغایرت اطلاعات", unreadable: "رسید ناخوانا", duplicate: "رسید تکراری", forged: "رسید دستکاری‌شده" }
const riskLabels: Record<string, string> = {
  amount_missing: "مبلغ یافت نشد", amount_mismatch: "مغایرت مبلغ", card_missing: "کارت مقصد یافت نشد",
  card_partial: "شمارهٔ کارت ناقص", card_mismatch: "مغایرت کارت مقصد", time_missing: "زمان یافت نشد",
  time_mismatch: "مغایرت زمان", status_unconfirmed: "موفقیت تراکنش نامشخص", tracking_missing: "شمارهٔ پیگیری یافت نشد",
  low_confidence: "اطمینان پایین پردازش تصویر", new_user: "کاربر تازه‌وارد", limited_history: "سابقهٔ پرداخت محدود",
  low_trust: "سطح اعتماد پایین", active_restriction: "کاربر دارای محدودیت", high_value: "مبلغ بالا",
  duplicate_sha: "فایل تکراری", duplicate_image: "تصویر مشابه", duplicate_tracking: "شمارهٔ پیگیری تکراری",
  duplicate_amount_time: "مبلغ و زمان تکراری", pipeline_failed: "خطا در پردازش رسید",
  editing_software: "نشانهٔ نرم‌افزار ویرایش", metadata_unreadable: "اطلاعات فایل خوانده نشد",
  unusual_aspect: "ابعاد نامعمول", low_visual_detail: "جزئیات تصویری کم", compression_variation: "فشرده‌سازی ناهمگون",
}
type Payment = Model<"PaymentOut">
type ReviewAction = Model<"Review">["action"]

function reviewBody(action: ReviewAction, data: FormData): Model<"Review"> {
  return action === "approve" ? { action } : { action, reason: string(data, "reason") as Model<"Rejection"> }
}

function ReviewReason() {
  return <Field label="دلیل رد رسید"><Select name="reason" required>
    <option value="">انتخاب کنید</option>{Object.entries(reasons).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
  </Select></Field>
}

export function Payments() {
  const [status, setStatus] = useState("")
  const [selected, select] = useState<number>()
  const [checked, setChecked] = useState<number[]>([])
  const [bulk, setBulk] = useState<ReviewAction>()
  const [message, setMessage] = useState("")
  const { offset, limit, setOffset } = usePagination()
  const session = useSession()
  const cache = useQueryClient()
  const reviewer = can(session, "payments.review")
  const query = useQuery({ queryKey: ["payments", offset, status], queryFn: () => read(api.GET(path("/payments"), { params: { query: { offset, limit, status: status || undefined } } })) })
  const eligible = query.data?.items.filter(r => r.provider === "card_to_card" && reviewStates.includes(r.status)) ?? []
  const selection = checked.filter(id => eligible.some(row => row.id === id))
  return <>
    <PageHeader title="پرداخت‌ها و بررسی رسید" description="تطبیق تصویر و اطلاعات واریز، تصمیم‌گیری و پیگیری نتیجه" />
    {message && <p className="notice" role="status">{message}</p>}
    <Listing query={query} onPage={value => { setOffset(value); setChecked([]) }} filters={<>
      <StateFilter value={status} onChange={value => { setStatus(value); setOffset(0); setChecked([]) }} states={["pending", ...reviewStates, "verifying", "approved", "auto_approved", "rejected", "refunded", "expired"]} />
      {reviewer && eligible.length > 0 && <Check checked={selection.length === eligible.length} onChange={event => setChecked(event.target.checked ? eligible.map(row => row.id) : [])}>انتخاب رسیدهای قابل بررسی این صفحه</Check>}
      {selection.length > 0 && <div className="toolbar">
        <Button variant="secondary" onClick={() => setBulk("approve")}><CheckCheck size={17} /> تأیید گروهی ({num(selection.length)})</Button>
        <Button variant="secondary" onClick={() => setBulk("reject")}>رد گروهی</Button>
      </div>}
    </>} columns={[
      ...(reviewer ? [{ title: "انتخاب", render: (row: Payment) => eligible.some(item => item.id === row.id) && <Check checked={selection.includes(row.id)} onChange={event => setChecked(current => event.target.checked ? [...current, row.id] : current.filter(id => id !== row.id))}><span className="sr-only">انتخاب پرداخت {num(row.id)}</span></Check> }] : []),
      { title: "پرداخت", render: row => num(row.id) }, { title: "کاربر", render: row => num(row.user_id) },
      { title: "مبلغ", render: row => money(row.unique_amount ?? row.amount) },
      { title: "وضعیت", render: row => <Status value={row.status} /> }, { title: "زمان ثبت", render: row => date(row.created_at) },
      { title: "عملیات", render: row => <EditButton onClick={() => select(row.id)}>{reviewer ? "مشاهدهٔ رسید" : "جزئیات"}</EditButton> },
    ]} />
    {selected !== undefined && <PaymentDetails payment_id={selected} close={() => select(undefined)} />}
    {bulk && <Dialog title={bulk === "approve" ? "تأیید گروهی رسیدها" : "رد گروهی رسیدها"} onClose={() => setBulk(undefined)}>
      <Form action="ثبت تصمیم گروهی" danger={bulk === "reject"} cancel={() => setBulk(undefined)} onSave={async data => {
        const body = reviewBody(bulk, data)
        let successful = 0
        const failed: number[] = []
        for (const payment_id of selection) {
          try {
            await read(api.POST(path("/payments/{payment_id}/review"), { params: { path: { payment_id } }, body }))
            successful += 1
          } catch { failed.push(payment_id) }
        }
        setMessage(`${num(successful)} تصمیم ثبت شد.${failed.length ? ` ثبت تصمیم برای پرداخت‌های ${failed.map(num).join("، ")} ناموفق بود.` : ""}`)
        setChecked(failed)
        setBulk(undefined)
        await Promise.all([cache.invalidateQueries({ queryKey: ["payments"] }), cache.invalidateQueries({ queryKey: ["dashboard"] })])
      }}>
        <p>این تصمیم برای {num(selection.length)} پرداخت انتخاب‌شده ثبت می‌شود.</p>
        {bulk === "reject" && <ReviewReason />}
      </Form>
    </Dialog>}
  </>
}

function ReceiptImage({ payment_id, receipt_id }: { payment_id: number; receipt_id: number }) {
  const [failed, setFailed] = useState(false)
  const src = resource(`/payments/${payment_id}/receipts/${receipt_id}/image`)
  return failed ? <div className="receipt-unavailable"><ImageOff size={23} /><span>تصویر در دسترس نیست.</span></div> :
    <div className="receipt-viewer">
      <img className="receipt-image" src={src} alt="تصویر رسید واریز" onError={() => setFailed(true)} />
      <Button variant="secondary" asChild><a href={src} target="_blank" rel="noopener noreferrer">بازکردن تصویر در اندازهٔ اصلی</a></Button>
    </div>
}

function Receipt({ receipt, payment }: { receipt: Model<"ReceiptOut">; payment: Payment }) {
  const fields = receipt.extracted_json
  const text = (key: string) => typeof fields?.[key] === "string" ? fields[key] as string : undefined
  return <article className="receipt-layout">
    <ReceiptImage payment_id={receipt.payment_id} receipt_id={receipt.id} />
    <div>
      <h3>رسید {num(receipt.id)}</h3>
      <Details items={[
        ["مبلغ مورد انتظار", money(payment.unique_amount ?? payment.amount)],
        ["مبلغ خوانده‌شده", typeof fields?.amount_rial === "number" ? money(fields.amount_rial) : "—"],
        ["مهلت پرداخت", date(payment.expires_at)], ["زمان خوانده‌شده", date(text("timestamp_utc"))],
        ["چهار رقم مقصد مورد انتظار", receipt.expected_destination_last4], ["چهار رقم مقصد خوانده‌شده", text("destination_last4")],
        ["چهار رقم مبدأ", text("source_last4")],
        ["چهار رقم پیگیری", text("tracking_last4")], ["امتیاز ریسک", receipt.risk_score === null ? "—" : num(receipt.risk_score)],
      ]} />
      {!!receipt.risk_flags.length && <div className="risk-flags" aria-label="علائم ریسک">{receipt.risk_flags.map(flag => <span key={flag}><bdi>{riskLabels[flag] ?? flag}</bdi></span>)}</div>}
      {!fields && <p className="muted">اطلاعات خوانده‌شده از تصویر هنوز در دسترس نیست.</p>}
    </div>
  </article>
}

function PaymentDetails({ payment_id, close }: { payment_id: number; close: () => void }) {
  const [decision, setDecision] = useState<ReviewAction | "refund">()
  const { offset, limit, setOffset } = usePagination()
  const session = useSession()
  const cache = useQueryClient()
  const secure = useSecure()
  const reviewer = can(session, "payments.review")
  const params = { path: { payment_id } }
  const item = useQuery({ queryKey: ["payments", payment_id, "detail"], queryFn: () => read(api.GET(path("/payments/{payment_id}"), { params })) })
  const receipts = useQuery({ queryKey: ["payments", payment_id, "receipts", offset], enabled: reviewer, queryFn: () => read(api.GET(path("/payments/{payment_id}/receipts"), { params: { ...params, query: { offset, limit } } })) })
  const payment = item.data
  return <Dialog title={`پرداخت ${num(payment_id)}`} onClose={close}>
    <ErrorNote error={item.error} />{item.isPending && <Loading />}
    {payment && <>
      <Details items={[
        ["کاربر", num(payment.user_id)], ["مبلغ پرداخت", money(payment.unique_amount ?? payment.amount)],
        ["وضعیت", <Status value={payment.status} />], ["ثبت درخواست", date(payment.created_at)],
        ["زمان دریافت", date(payment.captured_at)], ["دلیل تصمیم", payment.decision_reason],
      ]} />
      {reviewer && <Section title="تصویر و اطلاعات رسید">
        <ErrorNote error={receipts.error} />{receipts.isPending && <Loading />}
        {receipts.data && (!receipts.data.items.length ? <Empty>رسیدی برای این پرداخت ثبت نشده است.</Empty> :
          <>{receipts.data.items.map(receipt => <Receipt key={receipt.id} receipt={receipt} payment={payment} />)}
            <Pager {...receipts.data} onChange={setOffset} /></>)}
      </Section>}
      {!decision && <div className="toolbar">
        {reviewer && payment.provider === "card_to_card" && reviewStates.includes(payment.status) && <>
          <Button onClick={() => setDecision("approve")}>تأیید رسید</Button><Button variant="secondary" onClick={() => setDecision("reject")}>رد رسید</Button>
        </>}
        {can(session, "payments.refund") && payment.order_id && ["approved", "auto_approved"].includes(payment.status) && <Button variant="secondary" onClick={() => setDecision("refund")}>بازپرداخت سفارش ناموفق</Button>}
      </div>}
      {decision && <Form key={decision} action={decision === "approve" ? "ثبت تأیید رسید" : decision === "reject" ? "ثبت رد رسید" : "ثبت بازپرداخت"} danger={decision !== "approve"} cancel={() => setDecision(undefined)} onSave={async data => {
        if (decision === "refund") {
          await secure(() => read(api.POST(path("/payments/{payment_id}/refund"), { params, body: { reason: string(data, "reason") } })))
        } else {
          await read(api.POST(path("/payments/{payment_id}/review"), { params, body: reviewBody(decision, data) }))
        }
        setDecision(undefined)
        await Promise.all([cache.invalidateQueries({ queryKey: ["payments"] }), cache.invalidateQueries({ queryKey: ["dashboard"] })])
      }}>
        {decision === "approve" && <p>با ثبت تأیید، مبلغ {money(payment.unique_amount ?? payment.amount)} دریافت‌شده ثبت می‌شود.</p>}
        {decision === "reject" && <ReviewReason />}
        {decision === "refund" && <Field label="دلیل بازپرداخت"><Input name="reason" required maxLength={300} /></Field>}
      </Form>}
    </>}
  </Dialog>
}
