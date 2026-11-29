import { describe, expect, it } from "vitest"
import { date, digits, integer, money, quotaBytes, quotaInput, rialsFromToman, toman, tomanInput } from "./format"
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

  it("converts toman prices to exact rials and keeps legacy rial fractions editable", () => {
    expect(rialsFromToman("۵۰٬۰۰۰")).toBe(500_000)
    expect(toman(500_001)).toBe("۵۰٬۰۰۰٫۱ تومان")
    expect(rialsFromToman(tomanInput(500_001))).toBe(500_001)
    expect(rialsFromToman(tomanInput(Number.MAX_SAFE_INTEGER))).toBe(Number.MAX_SAFE_INTEGER)
    for (const invalid of ["-1", "3.19", "۱۲٬۳۴", "1e3", "900719925474099.2"]) {
      expect(() => rialsFromToman(invalid)).toThrow()
    }
  })

  it("accepts fractional gigabytes and preserves existing byte quotas when editing", () => {
    expect(quotaBytes("۰٫۵")).toBe(512 * 1024 ** 2)
    expect(quotaBytes("")).toBeNull()
    expect(quotaBytes(quotaInput(123456789))).toBe(123456789)
    expect(quotaInput(quotaBytes("0.1"))).toBe("0.1")
    for (const invalid of ["0", "-2", "3e4", "1.2.3", "8388608"]) {
      expect(() => quotaBytes(invalid)).toThrow()
    }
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
