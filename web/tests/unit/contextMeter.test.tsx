import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ContextMeter } from "../../src/components/ContextMeter";

const meter = () => screen.getByTitle(/context window/);

describe("ContextMeter", () => {
  it("shows how full the model's context window got", () => {
    render(<ContextMeter usage={{ input_tokens: 9000, output_tokens: 300, context_tokens: 4512, context_window: 8192 }} />);
    expect(meter().textContent).toContain("4,512 / 8,192");
    expect(meter().getAttribute("data-level")).toBe("ok");
  });

  it("warns as it fills, and turns red near the end", () => {
    const { rerender } = render(<ContextMeter usage={{ input_tokens: 1, output_tokens: 1, context_tokens: 6000, context_window: 8192 }} />);
    expect(meter().getAttribute("data-level")).toBe("warn"); // 73%
    rerender(<ContextMeter usage={{ input_tokens: 1, output_tokens: 1, context_tokens: 7500, context_window: 8192 }} />);
    expect(meter().getAttribute("data-level")).toBe("full"); // 92%
  });

  it("shows only the tokens when the window isn't known", () => {
    render(<ContextMeter usage={{ input_tokens: 1, output_tokens: 1, context_tokens: 4512 }} />);
    expect(meter().textContent).toContain("4,512");
    expect(meter().textContent).not.toContain("/");
  });

  it("shows nothing without a context count", () => {
    const { container } = render(<ContextMeter usage={{ input_tokens: 1, output_tokens: 1 }} />);
    expect(container.textContent).toBe("");
  });
});
