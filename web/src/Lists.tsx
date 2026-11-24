import type { ReactNode } from "react"
import type { UseQueryResult } from "@tanstack/react-query"
import { Button, ErrorNote, Loading, Pager, Table, type Column } from "./ui"

export function Listing<T extends { id: string | number }>({ query, columns, onPage, filters }: {
  query: UseQueryResult<{ items: T[]; limit: number; offset: number; total: number }>; columns: Column<T>[];
  onPage: (offset: number) => void; filters?: ReactNode;
}) {
  return <section className="surface">
    {filters && <div className="filters">{filters}</div>}
    <ErrorNote error={query.error} />
    {query.isPending && <Loading />}
    {query.data && <><Table columns={columns} rows={query.data.items} /><Pager {...query.data} onChange={onPage} /></>}
  </section>
}
export function EditButton({ onClick, children = "جزئیات" }: { onClick: () => void; children?: ReactNode }) {
  return <Button variant="secondary" onClick={onClick}>{children}</Button>
}
