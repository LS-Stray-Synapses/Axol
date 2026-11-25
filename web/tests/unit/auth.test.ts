import { describe, expect, it } from "vitest";
import { fetchMe, login, readLinkToken } from "../../src/auth";

const reply = (status: number, body: unknown) => async () =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

describe("auth", () => {
  it("knows who is logged in", async () => {
    expect(await fetchMe(reply(200, { user: { username: "lenos", role: "admin" } }))).toEqual({
      kind: "in",
      user: { username: "lenos", role: "admin" },
    });
  });

  it("reports logged out, and whether setup is needed", async () => {
    expect(await fetchMe(reply(401, { error: "not logged in", setup: true }))).toEqual({ kind: "out", setup: true });
  });

  it("treats a server that can't be reached as logged out", async () => {
    const down = async () => {
      throw new TypeError("failed to fetch");
    };
    expect(await fetchMe(down)).toEqual({ kind: "out", setup: false });
  });

  it("passes on the server's error message", async () => {
    expect(await login("lenos", "nope", reply(401, { error: "wrong username or password" }))).toEqual({
      ok: false,
      error: "wrong username or password",
    });
  });

  it("finds a setup or invite token in the address", () => {
    expect(readLinkToken("?setup=abc")).toEqual({ kind: "setup", token: "abc" });
    expect(readLinkToken("?invite=xyz")).toEqual({ kind: "invite", token: "xyz" });
    expect(readLinkToken("")).toBeNull();
  });
});
