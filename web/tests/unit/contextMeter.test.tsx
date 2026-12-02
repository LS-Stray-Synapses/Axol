import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ContextMeter } from "../../src/components/ContextMeter";

const ring = () => screen.getByRole("button", { name: /context window/ });
const level = () => ring().closest("[data-context]")!.getAttribute("data-level");
const HALF = { input_tokens: 9000, output_tokens: 300, context_tokens: 4512, context_window: 8192 };

describe("ContextMeter", () => {
  it("is only a ring: the numbers are in its name, not on screen", () => {
    render(<ContextMeter usage={HALF} />);
    expect(ring().getAttribute("aria-label")).toBe("context window 55% full");
    expect(ring().textContent).toBe("");
    expect(level()).toBe("ok");
  });

  it("warns as it fills, and turns red near the end", () => {
    const { rerender } = render(<ContextMeter usage={{ ...HALF, context_tokens: 6000 }} />);
    expect(level()).toBe("warn"); // 73%
    rerender(<ContextMeter usage={{ ...HALF, context_tokens: 7500 }} />);
    expect(level()).toBe("full"); // 92%
  });

  it("shows the details when pressed", () => {
    render(<ContextMeter usage={HALF} />);
    fireEvent.click(ring());
    const details = screen.getByRole("menu");
    expect(details.textContent).toContain("4,512 of 8,192 tokens");
    expect(details.textContent).toContain("55%");
    expect(details.textContent).toContain("read 9,000");
    expect(details.textContent).toContain("wrote 300");
  });

  it("says when the window's size isn't known", () => {
    render(<ContextMeter usage={{ input_tokens: 1, output_tokens: 1, context_tokens: 4512 }} />);
    expect(ring().getAttribute("aria-label")).toBe("context window: 4,512 tokens");
    fireEvent.click(ring());
    expect(screen.getByRole("menu").textContent).toContain("didn't say how many fit");
  });

  it("is an empty ring before the chat's first answer", () => {
    render(<ContextMeter usage={undefined} />);
    expect(ring().getAttribute("aria-label")).toBe("context window: no numbers yet");
    expect(level()).toBe("none");
    fireEvent.click(ring());
    expect(screen.getByRole("menu").textContent).toContain("after the model's next answer");
  });
});
