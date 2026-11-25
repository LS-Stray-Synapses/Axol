import { describe, expect, it, vi } from "vitest";
import { createServerStorage } from "../../src/serverStorage";

describe("server storage", () => {
  it("starts with what the server had", () => {
    const s = createServerStorage("axol.conversations.v1", '{"a":1}', () => {});
    expect(s.getItem("axol.conversations.v1")).toBe('{"a":1}');
    expect(s.getItem("something.else")).toBeNull();
  });

  it("sends every save to the server and remembers it", () => {
    const save = vi.fn();
    const s = createServerStorage("axol.conversations.v1", null, save);

    s.setItem("axol.conversations.v1", '{"b":2}');

    expect(save).toHaveBeenCalledWith('{"b":2}');
    expect(s.getItem("axol.conversations.v1")).toBe('{"b":2}');
  });

  it("ignores other keys", () => {
    const save = vi.fn();
    const s = createServerStorage("axol.conversations.v1", null, save);

    s.setItem("other", "x");

    expect(save).not.toHaveBeenCalled();
  });
});
