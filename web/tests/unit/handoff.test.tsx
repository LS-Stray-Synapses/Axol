import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const sent = vi.hoisted(() => [] as unknown[][]);
vi.mock("../../src/backend", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../src/backend")>()),
  sendHandoff: (...args: unknown[]) => (sent.push(args), true),
}));

import { HandoffCard } from "../../src/components/HandoffCard";

beforeEach(() => {
  sent.length = 0;
});

describe("handoff card", () => {
  it("Send emits handoff_send with the edited text", () => {
    render(<HandoffCard id="h1" text="original" />);
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "edited" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(sent).toEqual([["h1", "edited"]]);
  });
});