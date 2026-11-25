import { afterEach, describe, expect, it } from "vitest";
import { registerBuiltins } from "../../src/builtin";
import { _resetSlots, listSlots } from "../../src/slots";

const tabs = () => (listSlots()["sidebar.tabs"] ?? []).map((e) => e.id);

describe("built-in tabs by role", () => {
  afterEach(() => _resetSlots());

  it("gives admins the People tab", () => {
    registerBuiltins("admin");
    expect(tabs()).toContain("people");
  });

  it("doesn't give it to users", () => {
    registerBuiltins("user");
    expect(tabs()).not.toContain("people");
    expect(tabs()).toEqual(expect.arrayContaining(["chats", "memory", "tools", "workspace", "plugins"]));
  });
});
