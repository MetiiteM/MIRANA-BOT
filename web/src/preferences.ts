import { createContext, useContext } from "react"

export type InterfaceLanguage = "fa" | "en"
export type InterfaceTheme = "system" | "light" | "dark"
export const Preferences = createContext<{
  language: InterfaceLanguage
  theme: InterfaceTheme
  setLanguage: (language: InterfaceLanguage) => void
  setTheme: (theme: InterfaceTheme) => void
}>({
  language: "fa",
  theme: "system",
  setLanguage: () => {},
  setTheme: () => {},
})

export function usePreferences() { return useContext(Preferences) }
export function useWording() {
  const { language } = usePreferences()
  return (persian: string, english?: string) => language === "en" ? english ?? persian : persian
}
