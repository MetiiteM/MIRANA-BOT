import { Slot } from "@radix-ui/react-slot"
import { cva, type VariantProps } from "class-variance-authority"
import { clsx, type ClassValue } from "clsx"
import { AlertCircle, ChevronLeft, ChevronRight, LoaderCircle, X } from "lucide-react"
import { cloneElement, useEffect, useId, useRef, useState, type ComponentProps, type FormEvent, type ReactElement, type ReactNode } from "react"
import { twMerge } from "tailwind-merge"
import { date, label, num } from "./format"

export function cn(...inputs: ClassValue[]) { return twMerge(clsx(inputs)) }
const buttonStyles = cva("button", {
  variants: {
    variant: { primary: "button-primary", secondary: "button-secondary", ghost: "button-ghost", danger: "button-danger" },
    size: { regular: "button-regular", icon: "button-icon" },
  },
  defaultVariants: { variant: "primary", size: "regular" },
})

export function Button({ asChild, variant, size, type = "button", className, ...props }: ComponentProps<"button"> & VariantProps<typeof buttonStyles> & { asChild?: boolean }) {
  const Component = asChild ? Slot : "button"
  return <Component type={asChild ? undefined : type} className={cn(buttonStyles({ variant, size }), className)} {...props} />
}

export function Field({ label: title, hint, children }: {
  label: string; hint?: ReactNode; children: ReactElement<{ id?: string; "aria-describedby"?: string }>;
}) {
  const fallbackId = useId()
  const id = children.props.id ?? fallbackId
  const hintId = hint ? `${id}-hint` : undefined
  return <div className="field">
    <label htmlFor={id}>{title}</label>
    {cloneElement(children, { id, "aria-describedby": hintId })}
    {hint && <small id={hintId}>{hint}</small>}
  </div>
}
export function Input({ className, ...props }: ComponentProps<"input">) {
  return <input className={cn("input", className)} {...props} />
}
export function Select({ className, ...props }: ComponentProps<"select">) {
  return <select className={cn("input", className)} {...props} />
}
export function LinkDeliverySelect({ parent, value }: { parent: string; value?: "subscription" | "config" | null }) {
  return <Field label="نوع لینک اتصال"><Select name="link_delivery" defaultValue={value ?? ""}>
    <option value="">{parent}</option>
    <option value="subscription">لینک اشتراک</option>
    <option value="config">فقط لینک تکی کانفیگ</option>
  </Select></Field>
}
export function Textarea({ className, ...props }: ComponentProps<"textarea">) {
  return <textarea className={cn("input textarea", className)} {...props} />
}
export function Check({ children, ...props }: Omit<ComponentProps<"input">, "type"> & { children: ReactNode }) {
  return <label className="check"><input type="checkbox" {...props} /><span>{children}</span></label>
}
export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null
  return <div role="alert" className="notice notice-error"><AlertCircle size={18} aria-hidden="true" /><span>{error instanceof Error ? error.message : "درخواست انجام نشد."}</span></div>
}
export function Loading() { return <p role="status" className="loading"><LoaderCircle size={19} aria-hidden="true" /> در حال بارگذاری…</p> }
export function Empty({ children = "هنوز موردی برای نمایش وجود ندارد." }: { children?: ReactNode }) {
  return <p className="empty">{children}</p>
}
export function Status({ value }: { value: string }) {
  const tone = ["paid", "active", "captured", "healthy", "done", "approved", "completed", "succeeded"].includes(value)
    ? "good"
    : ["failed", "rejected", "blocked", "dead_letter", "expired", "down"].includes(value)
    ? "bad"
    : ["degraded", "needs_review", "pending_review", "verifying"].includes(value)
    ? "warn"
    : "neutral"
  return <span className={`status status-${tone}`}><i />{label(value)}</span>
}
export function PageHeader({ title, description, actions }: { title: string; description: string; actions?: ReactNode }) {
  return <header className="page-heading"><div><h1>{title}</h1><p>{description}</p></div>{actions}</header>
}
export function Section({ title, actions, children }: { title?: string; actions?: ReactNode; children: ReactNode }) {
  return <section className="surface">
    {(title || actions) && <header className="section-heading">{title && <h2>{title}</h2>}{actions}</header>}
    {children}
  </section>
}
export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  useEffect(() => {
    const dialog = ref.current
    const previous = document.activeElement
    dialog?.showModal()
    return () => {
      dialog?.close()
      if (previous instanceof HTMLElement) previous.focus()
    }
  }, [])
  return <dialog ref={ref} className="dialog" aria-labelledby={titleId} onCancel={event => { event.preventDefault(); onClose() }}>
    <header><h2 id={titleId}>{title}</h2><Button size="icon" variant="ghost" aria-label="بستن" onClick={onClose}><X size={20} aria-hidden="true" /></Button></header>
    <div className="dialog-body">{children}</div>
  </dialog>
}
export function Form({ onSave, children, action = "ذخیره", cancel, danger }: {
  onSave: (data: FormData) => Promise<void>; children: ReactNode; action?: string; cancel?: () => void; danger?: boolean;
}) {
  const [error, setError] = useState<unknown>(null)
  const [pending, setPending] = useState(false)
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending) return
    const data = new FormData(event.currentTarget)
    setError(null)
    setPending(true)
    try { await onSave(data) } catch (error) { setError(error) } finally { setPending(false) }
  }
  return <form className="form" onSubmit={submit}>
    <fieldset disabled={pending}>{children}</fieldset>
    <ErrorNote error={error} />
    <div className="form-actions">
      <Button type="submit" variant={danger ? "danger" : "primary"} disabled={pending}>{pending ? "در حال انجام…" : action}</Button>
      {cancel && <Button variant="secondary" onClick={cancel} disabled={pending}>انصراف</Button>}
    </div>
  </form>
}
export function Details({ items }: { items: [string, ReactNode][] }) {
  return <dl className="details">{items.map(([title, value]) => <div key={title}><dt>{title}</dt><dd>{value ?? "—"}</dd></div>)}</dl>
}
export function DateText({ value }: { value?: string | null }) {
  return value ? <time dateTime={value}>{date(value)}</time> : <>—</>
}
export type Column<T> = { title: string; render: (row: T) => ReactNode }
export function Table<T extends { id: number | string }>({ columns, rows }: { columns: Column<T>[]; rows: T[] }) {
  if (!rows.length) return <Empty />
  return <div className="table-wrap" tabIndex={0} aria-label="جدول داده‌ها">
    <table><thead><tr>{columns.map(col => <th key={col.title} scope="col">{col.title}</th>)}</tr></thead>
      <tbody>{rows.map(row => <tr key={row.id}>{columns.map(col => <td key={col.title}>{col.render(row)}</td>)}</tr>)}</tbody>
    </table>
  </div>
}
export const perPage = 20
export function usePagination() {
  const [offset, setOffset] = useState(0)
  return { offset, limit: perPage, setOffset }
}
export function Pager({ offset, limit, total, onChange }: { offset: number; limit: number; total: number; onChange: (offset: number) => void }) {
  if (offset === 0 && total <= limit) return null
  return <div className="pager">
    <span>{num(Math.min(offset + 1, total))} تا {num(Math.min(offset + limit, total))} از {num(total)}</span>
    <Button size="icon" variant="secondary" aria-label="صفحهٔ قبل" onClick={() => onChange(Math.max(0, offset - limit))} disabled={!offset}><ChevronRight size={18} aria-hidden="true" /></Button>
    <Button size="icon" variant="secondary" aria-label="صفحهٔ بعد" onClick={() => onChange(offset + limit)} disabled={offset + limit >= total}><ChevronLeft size={18} aria-hidden="true" /></Button>
  </div>
}
