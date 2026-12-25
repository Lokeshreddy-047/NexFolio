import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { getApiBaseUrl, apiRequest } from "../lib/api";

vi.mock("../lib/firebase", () => ({
  auth: {
    currentUser: null,
    authStateReady: vi.fn().mockResolvedValue(undefined),
  },
}));

describe("lib/api", () => {
  const originalEnv = process.env;

  beforeEach(() => {
    process.env = { ...originalEnv };
    vi.restoreAllMocks();
  });

  afterEach(() => {
    process.env = originalEnv;
  });

  it("returns default 127.0.0.1:8000 when env vars are unset", () => {
    delete process.env.NEXT_PUBLIC_API_BASE_URL;
    delete process.env.NEXT_PUBLIC_API_URL;
    expect(getApiBaseUrl()).toBe("http://127.0.0.1:8000");
  });

  it("strips trailing slash from NEXT_PUBLIC_API_BASE_URL", () => {
    process.env.NEXT_PUBLIC_API_BASE_URL = "https://api.nexfolio.in/";
    expect(getApiBaseUrl()).toBe("https://api.nexfolio.in");
  });

  it("throws formatted error when apiRequest receives non-OK response", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 404,
        json: async () => ({ detail: "Portfolio not found" }),
      })
    );

    await expect(apiRequest("/api/v1/portfolios/missing")).rejects.toThrow(
      "API error (404): Portfolio not found"
    );
  });
});
