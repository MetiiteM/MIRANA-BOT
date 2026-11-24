import { describe, expect, it } from "vitest"
import { date, digits, integer, money } from "./format"
import { reordered } from "./BotBuilder"

describe("Persian admin formatting", () => {
  it("normalizes Persian and Arabic digits and preserves exact integers", () => {
    expect(digits("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩")).toBe("01234567890123456789")
    expect(integer("-۵۰۰۰۰۱")).toBe(-500001)
    expect(() => integer("2.5")).toThrow()
    expect(() => integer("9007199254740992")).toThrow()
    expect(money(500001)).toBe("۵۰۰٬۰۰۱ ریال")
  })

  it("uses the Jalali date in Tehran at the new year boundary", () => {
    expect(date("2026-03-20T22:00:00Z")).toMatch(/۱۴۰۵.*فروردین|فروردین.*۱۴۰۵/)
    expect(date(null)).toBe("—")
  })
})

describe("menu ordering", () => {
  it("moves only the selected child and keeps the original array unchanged", () => {
    const children = [1, 2, 3, 4]
    expect(reordered(children, 1, 3)).toEqual([2, 3, 1, 4])
    expect(reordered(children, 4, 2)).toEqual([1, 4, 2, 3])
    expect(reordered(children, 999, 2)).toBe(children)
    expect(children).toEqual([1, 2, 3, 4])
  })
})
