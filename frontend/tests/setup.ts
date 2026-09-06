import "@testing-library/jest-dom/vitest"
import { afterEach, vi } from "vitest"
import { cleanup } from "@testing-library/react"

// jsdom no implementa scrollIntoView (lo usa ChatMessages en cada cambio)
Element.prototype.scrollIntoView = Element.prototype.scrollIntoView ?? vi.fn()

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})