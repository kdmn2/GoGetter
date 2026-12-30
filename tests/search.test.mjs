import assert from "node:assert/strict";
import test from "node:test";
import { compile, prepare, run, selected, setValues, sorted, suggest, toggleValue } from "../app/static/js/search.js";

const GB = 1024 ** 3;
const game = (o) => prepare({ slug: "x", title: "X", genres: [], themes: [], features: [], tags: [], developers: [], publishers: [], platforms: [], languages: [], names: "", status: "none", auto_update: null, ...o });
const games = [
  game({ slug: "baldurs_gate", linux: "works", steam: "yes", checked_at: Date.now() / 1000 - 86400, title: "Baldur's Gate", genres: ["Role-playing"], platforms: ["windows", "linux"], year: 1998, size: 14 * GB, status: "current", tags: ["Co-op nights"], developers: ["BioWare"], local: GB, watched: 1 }),
  game({ slug: "pokus", title: "Pokús", genres: ["Strategy"], platforms: ["windows"], year: 2005, size: GB, rating: 4.6 }),
  game({ slug: "secret", title: "Secret", hidden: 1, year: 2001, size: 1 }),
];
const find = (q) => sorted(run(games, compile(q), {}), compile(q).sort).map((g) => g.slug);

for (const [q, want] of [
  ["", ["baldurs_gate", "pokus"]], ["pokus", ["pokus"]], ["bioware", ["baldurs_gate"]], ["bg", ["baldurs_gate"]],
  ["genre:role-playing,strategy", ["baldurs_gate", "pokus"]], ["-genre:strategy", ["baldurs_gate"]],
  ["year:1998..2000", ["baldurs_gate"]], ["size:>10gb", ["baldurs_gate"]], ["size:<500mb", []], ["rating:>=4.5", ["pokus"]],
  ['tag:"co-op nights"', ["baldurs_gate"]], ["is:watched", ["baldurs_gate"]], ["is:hidden", ["secret"]],
  ["status:downloaded", ["baldurs_gate"]], ["sort:-size", ["pokus", "baldurs_gate"]], ["sort:size", ["baldurs_gate", "pokus"]],
  ["platform:linux gate", ["baldurs_gate"]],
  ["linux:works", ["baldurs_gate"]], ["linux:untried", ["pokus"]], ["-linux:untried", ["baldurs_gate"]],
  ["steam:yes", ["baldurs_gate"]], ["steam:no,unavailable", []], ["steam:unknown", ["pokus"]],
  ["verified:<30d", ["baldurs_gate"]], ["-verified:<30d", ["pokus"]],
  ["platform:windows-only", ["pokus"]], ["-platform:windows-only", ["baldurs_gate"]], ["platform:windows", ["baldurs_gate", "pokus"]],
]) test(`search: ${q || "(empty)"}`, () => assert.deepEqual(find(q), want));

test("facets edit the query and leave the rest alone", () => {
  let q = toggleValue("gate -genre:sport", "genre", "Role playing");
  assert.equal(q, 'gate -genre:sport genre:"Role playing"');
  q = toggleValue(q, "genre", "Strategy");
  assert.deepEqual(selected(q, "genre"), ["Role playing", "Strategy"]);
  assert.equal(setValues(q, "genre", []), "gate -genre:sport");
});
test("mistakes are explained", () => {
  assert.match(compile("foo:bar").problems[0], /no “foo:” filter/);
  assert.match(compile("size:big").problems[0], /isn't a value/);
});
test("suggestions", () => {
  assert.equal(suggest("ge", 2, games).items[0].insert, "genre:");
  assert.equal(suggest("platform:wine", 13, games).items.length, 0);
  assert.equal(suggest("platform:windows-", 17, games).items[0].insert, "platform:windows-only ");
  assert.equal(suggest("genre:str", 9, games).items[0].insert, "genre:Strategy ");
});
