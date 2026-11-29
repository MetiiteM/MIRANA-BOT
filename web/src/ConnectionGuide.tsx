import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import { api, path, read, type Model } from "./api/client"
import { string } from "./format"
import { Button, Dialog, ErrorNote, Field, Form, Input, Loading, Section, Select, Table, Textarea } from "./ui"

type AppEntry = Model<"GuideApp">
type Editor = { apps: AppEntry[]; item?: AppEntry; remove?: boolean }

const platforms: Record<AppEntry["platform"], string> = {
  android: "اندروید", ios: "آیفون و آیپد", windows: "ویندوز", macos: "مک", linux: "لینوکس", other: "سایر",
}

export function ConnectionGuide({ write }: { write: boolean }) {
  const cache = useQueryClient()
  const [editor, edit] = useState<Editor>()
  const query = useQuery({ queryKey: ["connection-guide"], queryFn: () => read(api.GET(path("/connection-guide"))) })
  function close() { edit(undefined) }
  async function save(previous: AppEntry[], apps: AppEntry[]) {
    try {
      const updated = await read(api.PUT(path("/connection-guide"), { body: { previous, apps } }))
      cache.setQueryData(["connection-guide"], updated)
      close()
    } catch (error) {
      await cache.invalidateQueries({ queryKey: ["connection-guide"] })
      throw error
    }
  }
  const item = editor?.item
  return <Section title="برنامه‌های راهنمای اتصال" actions={
    write && query.data && query.data.length < 12 && <Button onClick={() => edit({ apps: query.data })}>افزودن برنامه</Button>
  }>
    <ErrorNote error={query.error} />
    {query.isPending && <Loading />}
    {query.data?.length === 0 && <p>برنامه‌ای ثبت نشده است. برنامه‌های این فهرست در راهنمای اتصال ربات نمایش داده می‌شوند.</p>}
    {query.data && query.data.length > 0 && <Table rows={query.data} columns={[
      { title: "برنامه", render: row => <bdi>{row.name}</bdi> },
      { title: "سیستم‌عامل", render: row => platforms[row.platform] },
      { title: "توضیحات", render: row => row.description.length > 90 ? `${row.description.slice(0, 90)}…` : row.description },
      ...(write ? [{ title: "عملیات", render: (row: AppEntry) => <div className="toolbar">
        <Button variant="secondary" onClick={() => edit({ apps: query.data, item: row })}>ویرایش</Button>
        <Button variant="ghost" onClick={() => edit({ apps: query.data, item: row, remove: true })}>حذف</Button>
      </div> }] : []),
    ]} />}
    {editor && <Dialog title={editor.remove ? "حذف برنامه" : item ? "ویرایش برنامه" : "افزودن برنامه"} onClose={close}>
      {editor.remove ? <Form action="تأیید حذف" danger cancel={close} onSave={() => save(editor.apps, editor.apps.filter(row => row.id !== item?.id))}>
        <p>برنامهٔ <bdi>{item?.name}</bdi> از راهنمای اتصال حذف می‌شود.</p>
      </Form> : <Form cancel={close} onSave={async data => {
        const entry: AppEntry = {
          id: item?.id ?? crypto.randomUUID().replaceAll("-", "").slice(0, 16),
          name: string(data, "name"),
          platform: string(data, "platform") as AppEntry["platform"],
          description: string(data, "description"),
          description_en: string(data, "description_en") || null,
          download_url: string(data, "download_url"),
          instructions_url: string(data, "instructions_url") || null,
        }
        await save(editor.apps, item ? editor.apps.map(row => row.id === item.id ? entry : row) : [...editor.apps, entry])
      }}>
        <div className="field-grid">
          <Field label="نام برنامه"><Input name="name" defaultValue={item?.name} maxLength={48} required /></Field>
          <Field label="سیستم‌عامل"><Select name="platform" defaultValue={item?.platform ?? "android"}>
            {Object.entries(platforms).map(([value, label]) => <option value={value} key={value}>{label}</option>)}
          </Select></Field>
        </div>
        <Field label="توضیحات و مراحل اتصال"><Textarea name="description" defaultValue={item?.description} maxLength={1200} required /></Field>
        <Field label="لینک دریافت برنامه"><Input name="download_url" type="url" pattern="https://.+" title="نشانی HTTPS" defaultValue={item?.download_url} dir="ltr" maxLength={512} required /></Field>
        <details><summary>توضیح انگلیسی و لینک آموزش</summary><div className="form">
          <Field label="توضیحات انگلیسی"><Textarea name="description_en" defaultValue={item?.description_en ?? ""} maxLength={1200} dir="ltr" /></Field>
          <Field label="لینک آموزش"><Input name="instructions_url" type="url" pattern="https://.+" title="نشانی HTTPS" defaultValue={item?.instructions_url ?? ""} dir="ltr" maxLength={512} /></Field>
        </div></details>
      </Form>}
    </Dialog>}
  </Section>
}
