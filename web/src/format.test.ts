import { describe, expect, it } from "vitest"
import { date, digits, integer, money, quotaBytes, quotaChange, quotaInput, rialsFromToman, toman, tomanInput } from "./format"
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
    expect(quotaBytes("۰٫۵")).toBe(500_000_000)
    expect(quotaBytes("")).toBeNull()
    expect(quotaBytes(quotaInput(Number.MAX_SAFE_INTEGER))).toBe(Number.MAX_SAFE_INTEGER)
    expect(quotaChange("−۰٫۵")).toBe(-0.5)
    expect(quotaChange("+۲۵")).toBe(25)
    for (const invalid of ["1GB", "1.2.3", "3e2", "0.0000000001", "100001"]) {
      expect(() => quotaChange(invalid)).toThrow()
    }
    expect(quotaBytes("50")).toBe(50_000_000_000)
    expect(quotaBytes(quotaInput(50 * 1024 ** 3))).toBe(50 * 1024 ** 3)
    expect(quotaBytes("0.000000001")).toBe(1)
    expect(quotaBytes(quotaInput(123456789))).toBe(123456789)
    expect(quotaInput(quotaBytes("0.1"))).toBe("0.1")
    for (const invalid of ["0", "-2", "3e4", "1.2.3", "9007200"]) {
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
