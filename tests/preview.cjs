// Clicks through Settings against a running demo and takes screenshots. BASE=http://… OUT=folder node tests/preview.cjs
const { chromium } = require("playwright");
const base = process.env.BASE || "http://127.0.0.1:8095", out = process.env.OUT || "shots";
(async () => {
  const b = await chromium.launch(), problems = [];
  const open = async (viewport = { width: 1280, height: 860 }) => {
    const c = await b.newContext({ viewport, colorScheme: "dark" }), p = await c.newPage();
    p.setDefaultTimeout(8000);
    p.on("pageerror", (e) => problems.push(e.message));
    p.on("console", (m) => m.type() === "error" && !/400/.test(m.text()) && problems.push(m.text()));
    return p;
  };
  const shot = (p, n, o = {}) => p.screenshot({ path: `${out}/${n}.png`, ...o });
  const p = await open(), bar = p.locator(".save-bar");
  const step = async (name, fn) => { try { await fn(); console.log("ok  ", name); } catch (e) { console.log("FAIL", name, e.message.split("\n").slice(0, 6).join(" | ")); problems.push(name); await shot(p, `fail-${name.replace(/\W+/g, "-")}`); } };
  const expect = (ok, what) => { if (!ok) throw Error(what); };
  const server = async () => (await (await fetch(`${base}/api/state`)).json()).settings;
  const save = () => bar.getByRole("button", { name: "Save" }), discard = () => bar.getByRole("button", { name: "Discard" });
  const threads = p.getByLabel("Files at the same time"), theme = () => p.evaluate(() => document.documentElement.dataset.theme || "");
  await p.goto(`${base}/#/settings`); await bar.waitFor();

  await step("nothing to save at first", async () => { expect(await save().isDisabled() && await discard().isDisabled(), "buttons enabled"); });
  await step("edits wait for Save", async () => {
    await threads.fill("6"); await p.getByText("Save changelogs", { exact: true }).click(); await bar.getByText("2 unsaved changes").waitFor();
    expect((await server()).threads === 4, "saved too early"); await shot(p, "unsaved");
  });
  await step("typing the old value back is not a change", async () => { await threads.fill("4"); await bar.getByText("1 unsaved change").waitFor(); await threads.fill("6"); });
  await step("draft survives other pages", async () => {
    await p.getByRole("link", { name: "Storage" }).click(); await p.getByText("Some settings aren't saved yet").waitFor(); await shot(p, "reminder");
    await p.getByRole("link", { name: "Go back to them" }).click(); expect(await threads.inputValue() === "6", "lost the edit");
  });
  await step("discard", async () => { await discard().click(); expect(await threads.inputValue() === "4", "not reverted"); expect((await server()).save_changelogs === true, "changed"); });
  await step("save", async () => { await threads.fill("6"); await save().click(); await p.getByText("Settings saved").waitFor(); expect((await server()).threads === 6, "not saved"); await bar.getByText("All changes saved").waitFor(); });
  await step("invalid number is refused", async () => { await threads.fill("99"); await save().click(); await p.waitForTimeout(300); expect((await server()).threads === 6, "saved"); await bar.getByText("1 unsaved change").waitFor(); });
  await step("server refusal keeps the draft", async () => { await threads.fill("6"); await p.getByLabel("Game", { exact: true }).fill("x"); await save().click(); await p.getByText("include %gamename%").waitFor(); await bar.getByText("1 unsaved change").waitFor(); await discard().click(); });
  await step("look previews, reverts and persists", async () => {
    await p.getByText("Galaxy", { exact: true }).click(); expect(await theme() === "galaxy", "no preview");
    await discard().click(); expect(await theme() === "", "not reverted");
    await p.getByText("Galaxy", { exact: true }).click(); await p.getByText("Planet", { exact: true }).click(); await save().click(); await bar.getByText("All changes saved").waitFor();
    await p.reload(); await bar.waitFor(); expect(await theme() === "galaxy", "theme lost");
    expect(/planet/.test(await p.locator("link[rel=icon]").getAttribute("href")) && /planet/.test(await p.locator(".brand img").getAttribute("src")), "icon lost");
  });
  await step("appearance section", async () => { await p.goto(`${base}/#/settings`); await p.locator(".icons").scrollIntoViewIfNeeded(); await shot(p, "appearance"); });

  await step("windows-only filter", async () => {
    await p.goto(base); await p.waitForSelector(".covers"); await p.locator("aside").getByText("Windows only").click();
    await p.waitForFunction(() => /^\d+ of/.test(document.querySelector(".toolbar p").textContent));
    const n = parseInt(await p.locator(".toolbar p").textContent(), 10), lib = await (await fetch(`${base}/api/library`)).json();
    expect(n > 0 && n === lib.filter((g) => !g.hidden && g.platforms.join() === "windows").length, `wrong count ${n}`); await shot(p, "windows-only");
  });

  await step("details and store while selecting", async () => {
    await p.goto(base); await p.locator(".covers li").first().hover(); await p.locator(".covers li .pick input").nth(0).click(); await p.locator(".covers li .pick input").nth(1).click();
    await p.getByText("2 games selected").waitFor();
    const card = p.locator(".covers li").nth(2), store = card.getByRole("link", { name: /GOG store/ });
    await store.waitFor({ timeout: 40000 }); expect(/^https:\/\/www\.gog\.com\/.*game\//.test(await store.getAttribute("href")) && await store.getAttribute("target") === "_blank", "bad store link");
    await shot(p, "card-links");
    await card.getByRole("link", { name: /^Details of/ }).click(); await p.locator(".panel .hero").waitFor(); await p.getByRole("link", { name: "GOG store page" }).waitFor(); await p.waitForTimeout(400); await shot(p, "details-while-selecting");
    await p.getByRole("button", { name: "Close" }).click(); await p.locator(".panel").waitFor({ state: "detached" }); await p.getByText("2 games selected").waitFor();
    await card.locator(".art").click(); await p.getByText("3 games selected").waitFor();
    await p.getByRole("button", { name: "Table", exact: true }).click(); await p.waitForTimeout(300); await shot(p, "table"); await p.getByRole("button", { name: "Covers", exact: true }).click();
  });

  await step("linux status", async () => {
    const lib = await (await fetch(`${base}/api/library`)).json(), g = lib.find((x) => !x.hidden && !x.linux && x.local > 0);
    await p.goto(`${base}/#/game/${g.slug}`); await p.reload(); await p.getByLabel("Linux status", { exact: true }).selectOption("needs-work"); await p.getByText("Linux status saved").waitFor();
    expect(/protondb\.com\/search\?q=\w/.test(await p.getByRole("link", { name: "Search ProtonDB" }).getAttribute("href")), "bad ProtonDB link"); await p.waitForTimeout(400); await shot(p, "linux-game");
    expect((await (await fetch(`${base}/api/library/${g.slug}`)).json()).linux === "needs-work", "not saved");
    await p.getByRole("button", { name: "Close" }).click(); await p.locator("aside").getByText("Needs work", { exact: true }).click();
    await p.waitForFunction(() => /^2 of/.test(document.querySelector(".toolbar p").textContent)); await shot(p, "linux-filter");
    for (const i of [0, 1]) await p.locator(".covers li .pick input").nth(i).click();
    await p.getByText("2 games selected").waitFor();
    await p.getByLabel("More actions for the selection").click(); await p.getByRole("button", { name: "Set Linux status" }).click(); await p.waitForTimeout(300); await shot(p, "linux-bulk");
    await p.getByRole("button", { name: "Ported", exact: true }).click(); await p.getByText("2 games set to").waitFor();
    expect((await (await fetch(`${base}/api/library`)).json()).filter((x) => x.linux === "ported").length === 3, "bulk not saved");
    await p.goto(base); await p.getByRole("button", { name: "Table", exact: true }).click(); await p.waitForTimeout(300); await shot(p, "table-linux"); await p.getByRole("button", { name: "Covers", exact: true }).click();
  });
  await step("nightly file check", async () => {
    await p.goto(`${base}/#/settings`); await p.getByText("Check a few games every night").click(); await p.getByLabel("Games each night").fill("3"); await p.getByLabel("Start at").scrollIntoViewIfNeeded(); await shot(p, "nightly-check");
    await save().click(); await bar.getByText("All changes saved").waitFor(); const s = await server(); expect(s.verify_enabled && s.verify_games === 3 && s.verify_at === "03:00", "not saved");
    await p.getByRole("button", { name: "Check the next 3 games now" }).click(); await p.getByText("3 games will be checked").waitFor();
  });

  await step("steam comparison", async () => {
    await p.goto(`${base}/#/steam`); await p.getByText("sold on Steam too").first().waitFor();
    const d = await (await fetch(`${base}/api/steam`)).json(); expect(d.games.length === 7 && d.owned.yes > 0, "wrong lists");
    await p.waitForTimeout(300); await shot(p, "steam"); await p.getByLabel("Search this list").fill("sierra"); await p.getByText("1 game", { exact: true }).waitFor(); await p.getByLabel("Search this list").fill("");
    await p.getByRole("button", { name: "It's on Steam" }).first().click(); await p.getByText("6 games", { exact: true }).waitFor();
    await p.getByText("1 game you marked").click(); await p.getByRole("button", { name: "Undo" }).click(); await p.getByText("7 games", { exact: true }).waitFor();
    await p.getByRole("link", { name: "Sold on Steam too" }).click(); await p.waitForFunction((n) => document.querySelector(".toolbar p")?.textContent.startsWith(`${n} of`), d.owned.yes); await shot(p, "steam-filter");
    await p.locator(".card-links a").first().click(); await p.getByRole("link", { name: "Steam store page" }).waitFor(); await p.waitForTimeout(400); await shot(p, "steam-game");
  });

  await step("storage wall is to scale", async () => {
    await p.goto(`${base}/#/storage`); await p.waitForSelector(".tile"); await p.waitForTimeout(900);
    const lib = (await (await fetch(`${base}/api/library`)).json()).filter((g) => g.local > 0).sort((a, b) => b.local - a.local), size = Object.fromEntries(lib.map((g) => [g.slug, g.local]));
    const wall = () => p.evaluate(() => ({ w: document.querySelector(".wall").clientWidth, h: document.querySelector(".wall").clientHeight, tiles: [...document.querySelectorAll(".tile")].map((t) => {
      const [x, y, w, h] = ["left", "top", "width", "height"].map((k) => parseFloat(t.style[k])); return { slug: decodeURIComponent(t.querySelector("a").hash.split("/").pop()), x, y, w, h }; }) }));
    const check = (v, games) => {
      const all = games.reduce((n, g) => n + g.local, 0);
      expect(v.tiles.map((t) => t.slug).join() === games.map((g) => g.slug).join(), "not every game, biggest first");
      for (const t of v.tiles) {
        const g = Math.min(2, t.w / 8, t.h / 8), share = ((t.w + 2 * g) * (t.h + 2 * g)) / (v.w * v.h); // the gap around a tile belongs to its area
        expect(Math.abs(share / (size[t.slug] / all) - 1) < .02, `${t.slug} takes ${share} of the wall instead of ${size[t.slug] / all}`);
        expect(t.x >= 0 && t.y >= 0 && t.x + t.w <= v.w + 1 && t.y + t.h <= v.h + 1, `${t.slug} sticks out`);
      }
      v.tiles.forEach((a, i) => v.tiles.slice(i + 1).forEach((b) => expect(a.x + a.w <= b.x + .01 || b.x + b.w <= a.x + .01 || a.y + a.h <= b.y + .01 || b.y + b.h <= a.y + .01, `${a.slug} covers ${b.slug}`)));
    };
    check(await wall(), lib); await shot(p, "storage-wall");
    await p.getByRole("button", { name: "Under 5 GB" }).click(); await p.waitForTimeout(900); check(await wall(), lib.filter((g) => g.local < 5 * 1024 ** 3)); await shot(p, "storage-zoom");
    await p.locator(".tile a").last().hover(); await p.locator(".wall-tip").waitFor();
    const phone = await open({ width: 390, height: 844 }); await phone.goto(`${base}/#/storage`); await phone.waitForSelector(".tile"); await phone.waitForTimeout(1500); await shot(phone, "mobile-storage");
    expect(await phone.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "phone page scrolls sideways"); await phone.close();
    await p.locator(".tile a").first().click(); await p.locator(".panel .hero").waitFor(); await p.getByRole("button", { name: "Close" }).click();
  });

  const looks = [["dark", "shelf"], ["light", "shelf"], ["amethyst", "dpad"], ["lilac", "letter"], ["galaxy", "planet"], ["oxblood", "fetch"], ["midnight", "shelf"]];
  await Promise.all(looks.map(async ([t, i]) => {
    const q = await open();
    await q.addInitScript(([t, i]) => { localStorage.setItem("theme", t); localStorage.setItem("icon", i); }, [t, i]);
    await q.goto(base); await q.waitForSelector(".covers img"); await q.waitForTimeout(2500); await shot(q, `library-${t}`);
    await q.goto(`${base}/#/storage`); await q.waitForSelector(".disk"); await q.waitForTimeout(300); await shot(q, `storage-${t}`);
  }));
  const fits = async (q, name) => {
    const wide = await q.evaluate(() => document.documentElement.scrollWidth <= innerWidth ? "" : [...document.querySelectorAll("main *")].filter((e) => e.getBoundingClientRect().right > innerWidth + 1 && !e.closest(".table-wrap")).slice(0, 4).map((e) => `${e.tagName}.${e.className}: ${e.textContent.slice(0, 80)}`).join(" | ") || "something outside main");
    expect(!wide, `phone ${name} page scrolls sideways: ${wide}`);
  };
  const n = await open({ width: 390, height: 844 });
  await n.goto(base); await n.waitForSelector(".card-links"); await n.locator(".covers li").nth(3).scrollIntoViewIfNeeded(); await n.waitForTimeout(800); await shot(n, "mobile-library");
  const w = await open({ width: 390, height: 844 });
  await w.goto(`${base}/#/steam`); await w.waitForSelector(".table-wrap"); await shot(w, "mobile-steam");
  await fits(w, "Steam");
  const m = await open({ width: 390, height: 844 });
  await m.goto(`${base}/#/settings`); await m.waitForSelector(".save-bar"); await m.locator(".looks").first().scrollIntoViewIfNeeded(); await shot(m, "mobile-appearance");
  await fits(m, "settings");
  await b.close();
  if (problems.length) { console.log("PROBLEMS\n" + problems.join("\n")); process.exit(1); }
})().catch((e) => { console.log(e); process.exit(1); });
