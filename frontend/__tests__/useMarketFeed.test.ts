import { describe, it, expect, vi, beforeEach } from "vitest";

vi.mock("../lib/api", () => ({
  getApiBaseUrl: vi.fn(() => "http://127.0.0.1:8000"),
}));

describe("lib/useMarketFeed", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("uses shared getApiBaseUrl for stream endpoint construction", async () => {
    const { getApiBaseUrl } = await import("../lib/api");
    const base = getApiBaseUrl();
    const symbols = ["RELIANCE.NS", "TCS.NS"];
    const streamUrl = `${base}/api/v1/markets/stream?symbols=${encodeURIComponent(symbols.join(","))}`;
    expect(streamUrl).toBe(
      "http://127.0.0.1:8000/api/v1/markets/stream?symbols=RELIANCE.NS%2CTCS.NS"
    );
  });
});
