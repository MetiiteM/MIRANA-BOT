import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ArrowDown, ArrowUp, ChevronRight, GripVertical, MessageCircle } from "lucide-react"
import { useRef, useState } from "react"
import { api, path, read, type Model } from "./api/client"
import { can, useSession } from "./auth"
import { visibility, VisibilityFields } from "./Catalog"
import { ConnectionGuide } from "./ConnectionGuide"
import { integer, optionalInteger, string } from "./format"
import { Button, Check, Dialog, Empty, ErrorNote, Field, Form, Input, Loading, PageHeader, Pager, Section, Select, Status, Table, Textarea, usePagination } from "./ui"

type Node = Model<"MenuOut">
type Kind = Model<"MenuValue">["type"]
type Language = "fa" | "en"
type Draft = Pick<Node, "id" | "labels" | "enabled" | "same_row">
const kinds: Record<Kind, string> = { submenu: "زیرمنو", page: "صفحهٔ متنی", url: "پیوند", action: "عملیات ربات", webapp: "وب‌اپ تلگرام" }
const actions = { buy: "خرید اشتراک", my_services: "سرویس‌های من", wallet: "کیف پول", profile: "پروفایل", language: "زبان", trial: "اشتراک آزمایشی", support: "پشتیبانی", referral: "معرفی دوستان" }
const name = (node: Node, lang: Language = "fa") => node.labels?.[lang] || node.labels?.fa || node.key
export function reordered(ids: number[], from: number, to: number) {
  const start = ids.indexOf(from)
  const end = ids.indexOf(to)
  if (start < 0 || end < 0 || start === end) return ids
  const next = ids.slice()
  next.splice(start, 1)
  next.splice(end, 0, from)
  return next
}

export function BotBuilder() {
  const write = can(useSession(), "menus.write")
  const [tab, setTab] = useState<"menu" | "texts" | "guide">("menu")
  return <>
    <PageHeader title="منوساز ربات" description="چیدمان دکمه‌ها و متن‌های فارسی و انگلیسی تلگرام" />
    <div className="toolbar tabs">
      <Button variant={tab === "menu" ? "primary" : "secondary"} onClick={() => setTab("menu")}>ساختار منو</Button>
      <Button variant={tab === "texts" ? "primary" : "secondary"} onClick={() => setTab("texts")}>متن‌ها و ترجمه‌ها</Button>
      <Button variant={tab === "guide" ? "primary" : "secondary"} onClick={() => setTab("guide")}>راهنمای اتصال</Button>
    </div>
    {tab === "menu" && <MenuBuilder write={write} />}
    {tab === "texts" && <Texts write={write} />}
    {tab === "guide" && <ConnectionGuide write={write} />}
  </>
}

function MenuBuilder({ write }: { write: boolean }) {
  const cache = useQueryClient()
  const [parentId, setParent] = useState<number>()
  const [previewId, setPreview] = useState<number>()
  const [editor, edit] = useState<Node | "new">()
  const [draft, setDraft] = useState<Draft>()
  const dragId = useRef<number | null>(null)
  const query = useQuery({ queryKey: ["menus"], queryFn: () => read(api.GET(path("/menus"))) })
  const nodes = query.data ?? []
  const root = nodes.find(node => node.parent_id === null)
  const parent = nodes.find(node => node.id === parentId && node.type === "submenu") ?? root
  const children = parent ? nodes.filter(node => node.parent_id === parent.id) : []
  const sort = useMutation({ mutationFn: ({ parent_id, child_ids }: { parent_id: number; child_ids: number[] }) => read(api.POST(path("/menus/reorder"), { body: { parent_id, child_ids } })), onSuccess: () => cache.invalidateQueries({ queryKey: ["menus"] }) })

  function move(from: number, to: number) {
    if (!parent || sort.isPending) return
    const ids = children.map(node => node.id)
    const next = reordered(ids, from, to)
    if (next !== ids) sort.mutate({ parent_id: parent.id, child_ids: next })
  }
  function enter(id?: number | null) {
    setParent(id ?? undefined)
    setPreview(id ?? undefined)
  }
  const previewNodes = draft ? nodes.map(node => node.id === draft.id ? { ...node, ...draft } : node) : nodes
  return <div className="builder-grid">
    <Section title={parent ? name(parent) : "دکمه‌های منو"} actions={write && parent && <Button onClick={() => edit("new")}>دکمهٔ جدید</Button>}>
      {parent && parent.id !== root?.id && <Button variant="ghost" onClick={() => enter(parent.parent_id)}><ChevronRight size={18} /> منوی بالاتر</Button>}
      <ErrorNote error={query.error ?? sort.error} />
      {query.isPending && <Loading />}
      {query.data && (children.length ? <ul className="menu-list">
        {children.map((node, index) => <li key={node.id} onDragOver={event => { if (write) event.preventDefault() }} onDrop={event => {
          if (!write) return
          event.preventDefault()
          if (dragId.current !== null) move(dragId.current, node.id)
          dragId.current = null
        }}>
          {write && <span className="drag-handle" draggable={!sort.isPending} aria-hidden="true" onDragStart={event => {
            dragId.current = node.id
            event.dataTransfer.effectAllowed = "move"
            event.dataTransfer.setData("text/plain", String(node.id))
          }} onDragEnd={() => { dragId.current = null }}><GripVertical size={19} /></span>}
          <div className="menu-row-name"><strong>{node.icon} {name(node)}</strong><small>{kinds[node.type as Kind] ?? node.type}{node.same_row && " · کنار دکمهٔ قبلی"}</small></div>
          {!node.enabled && <Status value="disabled" />}
          <div className="menu-row-actions">
            {node.type === "submenu" && <Button variant="ghost" onClick={() => enter(node.id)}>باز کردن</Button>}
            {write && <>
              <Button size="icon" variant="ghost" aria-label={`بالا بردن ${name(node)}`} disabled={sort.isPending || index === 0} onClick={() => { const previous = children[index - 1]; if (previous) move(node.id, previous.id) }}><ArrowUp size={17} /></Button>
              <Button size="icon" variant="ghost" aria-label={`پایین بردن ${name(node)}`} disabled={sort.isPending || index === children.length - 1} onClick={() => { const after = children[index + 1]; if (after) move(node.id, after.id) }}><ArrowDown size={17} /></Button>
              <Button variant="secondary" onClick={() => edit(node)} aria-label={`ویرایش ${name(node)}`}>ویرایش</Button>
            </>}
          </div>
        </li>)}
      </ul> : <Empty>در این منو هنوز دکمه‌ای وجود ندارد.</Empty>)}
    </Section>
    <Preview menu={previewNodes} selected={previewId ?? root?.id} onSelect={setPreview} />
    {editor && parent && <NodeEditor node={editor === "new" ? undefined : editor} parent={parent} menu={nodes} close={() => { edit(undefined); setDraft(undefined) }} onDraft={setDraft} />}
  </div>
}

function Preview({ menu, selected, onSelect }: { menu: Node[]; selected?: number; onSelect: (id: number) => void }) {
  const [lang, setLang] = useState<Language>("fa")
  const [trust, setTrust] = useState("0")
  const [roles, setRoles] = useState("user")
  const [flags, setFlags] = useState("")
  const open = menu.find(node => node.id === selected)
  const key = open?.type === "page" ? String(open.payload_json.text_key ?? "") : open?.parent_id === null ? "main_menu" : ""
  const texts = useQuery({
    queryKey: ["texts", "preview", lang],
    queryFn: async () => {
      const rows: Model<"TextOut">[] = []
      let offset = 0
      while (true) {
        const page = await read(api.GET(path("/texts"), { params: { query: { lang, offset, limit: 100 } } }))
        rows.push(...page.items)
        offset += page.items.length
        if (!page.items.length || offset >= page.total) return rows
      }
    },
  })
  const value = texts.data?.find(item => item.key === key)?.value
  const split = (value: string) => value.split(/[,،]/).map(item => item.trim())
  const rows: [Node, ...Node[]][] = []
  for (const node of menu) {
    if (!open || node.parent_id !== open.id) continue
    const previous = rows.at(-1)
    if (node.same_row && previous?.length === 1) previous.push(node)
    else rows.push([node])
  }
  function visible(node: Node) {
    if (!node.enabled || !node.available || node.type === "webapp" || (!node.labels?.[lang] && !node.labels?.fa)) return false
    const { flags: needed, roles: allowed, trust: min } = node.visibility_json
    return (!Array.isArray(needed) || needed.every(flag => split(flags).includes(String(flag)))) &&
      (!Array.isArray(allowed) || !allowed.length || allowed.some(role => split(roles).includes(String(role)))) &&
      (typeof min !== "number" || min <= Number(trust))
  }
  const visibleRows = rows.map(row => row.filter(visible)).filter(row => row.length > 0)
  const title = open?.type === "action" || open?.type === "url" ? name(open, lang) : value ?? (open ? name(open, lang) : "—")
  const firstBreak = title.indexOf("\n")
  const titled = open?.type !== "page" || ["guide", "rules", "support"].includes(key)
  const previewContent = !titled ? title : firstBreak === -1 ? <strong>{title}</strong> :
    <><strong>{title.slice(0, firstBreak)}</strong>{title.slice(firstBreak)}</>
  return <Section title="پیش‌نمایش تلگرام" actions={<Select aria-label="زبان پیش‌نمایش" value={lang} onChange={event => setLang(event.target.value as Language)}><option value="fa">فارسی</option><option value="en">English</option></Select>}>
    <div className="chat-preview" dir={lang === "fa" ? "rtl" : "ltr"}>
      <div className="chat-header"><MessageCircle size={21} /><strong>{lang === "fa" ? "ربات میر‌انا" : "Mirana bot"}</strong></div>
      <div className="chat-bubble">{previewContent}</div>
      <div className="chat-buttons">{visibleRows.map(row => <div key={row.map(node => node.id).join("-")} className="chat-button-row">
        {row.map(node => <button key={node.id} className={node.key === "buy" && node.action_ref === "buy" ? "chat-primary" : undefined} onClick={() => onSelect(node.id)}>{node.icon} {name(node, lang)}</button>)}
      </div>)}
        {open?.parent_id != null && <button onClick={() => onSelect(open.parent_id!)}>{lang === "fa" ? "بازگشت" : "Back"}</button>}
      </div>
    </div>
    <ErrorNote error={texts.error} />
    <details className="preview-audience"><summary>نمایش برای گروه مخاطب</summary><div className="form">
      <Field label="سطح اعتماد"><Input type="number" dir="ltr" min={0} value={trust} onChange={event => setTrust(event.target.value)} /></Field>
      <Field label="نقش‌ها"><Input dir="ltr" value={roles} onChange={event => setRoles(event.target.value)} /></Field>
      <Field label="قابلیت‌های فعال"><Input dir="ltr" value={flags} onChange={event => setFlags(event.target.value)} /></Field>
    </div></details>
  </Section>
}

function NodeEditor({ node, parent, menu, close, onDraft }: { node?: Node; parent: Node; menu: Node[]; close: () => void; onDraft: (value: Draft) => void }) {
  const [type, setType] = useState<Kind>((node?.type as Kind | undefined) ?? "page")
  const [fa, setFa] = useState(node?.labels?.fa ?? "")
  const [en, setEn] = useState(node?.labels?.en ?? "")
  const [enabled, setEnabled] = useState(node?.enabled ?? true)
  const [sameRow, setSameRow] = useState(node?.same_row ?? false)
  const [remove, setRemove] = useState(false)
  const cache = useQueryClient()
  const childless = !menu.some(x => x.parent_id === node?.id)
  const submenus = menu.filter(item => {
    if (item.type !== "submenu") return false
    let ancestor: Node | undefined = item
    while (ancestor && node) {
      if (ancestor.id === node.id) return false
      const parentId: number | null = ancestor.parent_id
      ancestor = menu.find(n => n.id === parentId)
    }
    return true
  })
  return <Dialog title={node ? `ویرایش ${name(node)}` : "دکمهٔ جدید"} onClose={close}>
    {remove && node ? <Form danger action="حذف دکمه" cancel={() => setRemove(false)} onSave={async () => {
      await read(api.DELETE(path("/menus/{node_id}"), { params: { path: { node_id: node.id } } }))
      await cache.invalidateQueries({ queryKey: ["menus"] })
      close()
    }}><p>این دکمه از منوی ربات حذف می‌شود.</p></Form> : <>
      <Form cancel={close} onSave={async data => {
        const labels: Model<"MenuValue">["labels"] = {}
        if (fa.trim()) labels.fa = fa.trim()
        if (en.trim()) labels.en = en.trim()
        if (!labels.fa && !labels.en) throw new Error("برچسب دکمه را دست‌کم به یک زبان وارد کنید.")
        const body: Model<"MenuValue"> = {
          labels, type, enabled, same_row: sameRow, key: string(data, "key"), parent_id: optionalInteger(data.get("parent")),
          icon: string(data, "icon") || null, sort: integer(data.get("sort")), visibility: visibility(data),
          action_ref: type === "action" ? string(data, "action") : null,
          text_key: type === "page" ? string(data, "text") : null,
          url: type === "url" || type === "webapp" ? string(data, "url") : null,
        }
        if (node) await read(api.PUT(path("/menus/{node_id}"), { params: { path: { node_id: node.id } }, body }))
        else await read(api.POST(path("/menus"), { body }))
        await cache.invalidateQueries({ queryKey: ["menus"] })
        close()
      }}>
        <div className="field-grid">
          <Field label="برچسب فارسی"><Input value={fa} maxLength={64} onChange={event => { setFa(event.target.value); if (node) onDraft({ id: node.id, enabled, same_row: sameRow, labels: { fa: event.target.value, en } }) }} /></Field>
          <Field label="برچسب انگلیسی"><Input value={en} maxLength={64} dir="ltr" onChange={event => { setEn(event.target.value); if (node) onDraft({ id: node.id, enabled, same_row: sameRow, labels: { fa, en: event.target.value } }) }} /></Field>
          <Field label="شناسهٔ دکمه"><Input name="key" required defaultValue={node?.key} pattern="[a-z][a-z0-9_.\-]*" dir="ltr" /></Field>
          <Field label="منوی والد"><Select name="parent" required defaultValue={node?.parent_id ?? parent.id}>{submenus.map(item => <option key={item.id} value={item.id}>{name(item)}</option>)}</Select></Field>
          <Field label="نوع دکمه"><Select name="kind" value={type} onChange={event => setType(event.target.value as Kind)}>
            {Object.entries(kinds).filter(([key]) => childless || key === "submenu").map(([key, title]) => <option key={key} value={key}>{title}</option>)}
          </Select></Field>
          <Field label="آیکون یا ایموجی"><Input name="icon" maxLength={32} defaultValue={node?.icon ?? ""} /></Field>
        </div>
        {type === "action" && <Field label="عملیات"><Select name="action" required defaultValue={node?.action_ref ?? ""}><option value="">انتخاب کنید</option>{Object.entries(actions).map(([key, title]) => <option key={key} value={key}>{title}</option>)}</Select></Field>}
        {type === "page" && <Field label="شناسهٔ متن"><Input name="text" dir="ltr" required defaultValue={String(node?.payload_json.text_key ?? "")} /></Field>}
        {(type === "url" || type === "webapp") && <Field label="نشانی مقصد"><Input name="url" dir="ltr" type="url" required defaultValue={String(node?.payload_json.url ?? "")} /></Field>}
        <Field label="ترتیب"><Input name="sort" required dir="ltr" inputMode="numeric" defaultValue={node?.sort ?? ((menu.filter(child => child.parent_id === parent.id).at(-1)?.sort ?? 0) + 10)} /></Field>
        <Field label="چیدمان دکمه"><Select value={sameRow ? "paired" : "single"} onChange={event => {
          const paired = event.target.value === "paired"
          setSameRow(paired)
          if (node) onDraft({ id: node.id, enabled, same_row: paired, labels: { fa, en } })
        }}><option value="single">شروع ردیف جدید</option><option value="paired">کنار دکمهٔ قبلی، اگر جا باشد</option></Select></Field>
        <Check checked={enabled} onChange={event => { setEnabled(event.target.checked); if (node) onDraft({ id: node.id, enabled: event.target.checked, same_row: sameRow, labels: { fa, en } }) }}>نمایش در ربات</Check>
        <details><summary>شرایط نمایش</summary><div className="form"><VisibilityFields value={node?.visibility_json} /></div></details>
      </Form>
      {node && childless && <Button variant="danger" onClick={() => setRemove(true)}>حذف دکمه</Button>}
    </>}
  </Dialog>
}

function Texts({ write }: { write: boolean }) {
  const { offset, limit, setOffset } = usePagination()
  const [lang, setLang] = useState<Language>("fa")
  const [editor, edit] = useState<Model<"TextOut"> | "new">()
  const [reset, setReset] = useState(false)
  const cache = useQueryClient()
  const query = useQuery({ queryKey: ["texts", lang, offset], queryFn: () => read(api.GET(path("/texts"), { params: { query: { lang, offset, limit } } })) })
  const row = editor && editor !== "new" ? editor : undefined
  const close = () => { edit(undefined); setReset(false) }
  return <>
    <Section title="متن‌ها و ترجمه‌های ربات" actions={<div className="toolbar">
      <Select aria-label="زبان متن" value={lang} onChange={event => { setLang(event.target.value as Language); setOffset(0) }}><option value="fa">فارسی</option><option value="en">انگلیسی</option></Select>
      {write && <Button onClick={() => edit("new")}>افزودن متن</Button>}
    </div>}>
      <ErrorNote error={query.error} />{query.isPending && <Loading />}
      {query.data && <><Table rows={query.data.items.map(item => ({ ...item, id: item.key }))} columns={[
        { title: "شناسه", render: item => <bdi>{item.key}</bdi> }, { title: "متن", render: item => <span className="text-preview">{item.value}</span> },
        ...(write ? [{ title: "عملیات", render: (item: Model<"TextOut">) => <Button variant="secondary" onClick={() => edit(item)}>ویرایش متن</Button> }] : []),
      ]} /><Pager {...query.data} onChange={setOffset} /></>}
    </Section>
    {editor && <Dialog title={row ? `ویرایش متن ${row.key}` : "افزودن متن"} onClose={close}>
      {reset && row ? <Form danger action="بازگرداندن متن پیش‌فرض" cancel={() => setReset(false)} onSave={async () => {
        await read(api.DELETE(path("/texts/{key}/{lang}"), { params: { path: { key: row.key, lang } } }))
        await cache.invalidateQueries({ queryKey: ["texts"] })
        close()
      }}><p>متن ذخیره‌شدهٔ این زبان حذف می‌شود و ربات متن پیش‌فرض یا زبان جایگزین را نمایش می‌دهد.</p></Form> : <>
        <Form cancel={close} onSave={async data => {
          const key = string(data, "key")
          await read(api.PUT(path("/texts/{key}/{lang}"), { params: { path: { key, lang } }, body: { value: String(data.get("value")) } }))
          await cache.invalidateQueries({ queryKey: ["texts"] })
          close()
        }}>
          <Field label="شناسهٔ متن"><Input name="key" required readOnly={!!row} defaultValue={row?.key} dir="ltr" pattern="[a-z][a-z0-9_.\-]*" /></Field>
          <Field label={lang === "fa" ? "متن فارسی" : "متن انگلیسی"}><Textarea name="value" defaultValue={row?.value ?? ""} dir={lang === "fa" ? "rtl" : "ltr"} required maxLength={4096} /></Field>
        </Form>
        {row && <Button variant="danger" onClick={() => setReset(true)}>بازگرداندن متن پیش‌فرض</Button>}
      </>}
    </Dialog>}
  </>
}
