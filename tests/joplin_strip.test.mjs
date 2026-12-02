// deploy/joplin/lists.mjs strip against a made-up Joplin profile: a notes table in database.sqlite and a stand-in for
// the Joplin CLI that stores `set ID body -- TEXT` there. Plain Node 22 (node:sqlite, node:test), no npm install:
//
//   node --test tests/joplin_strip.test.mjs
import {test} from "node:test";
import assert from "node:assert/strict";
import {DatabaseSync} from "node:sqlite";
import {execFileSync} from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {fileURLToPath} from "node:url";

const LISTS = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "deploy", "joplin", "lists.mjs");
const ID = "0123456789abcdef0123456789abcdef";
const FAKE_CLI = `#!/usr/bin/env node
import {DatabaseSync} from "node:sqlite";
const a = process.argv.slice(2), prof = a[1], rest = a.slice(2);
if (rest[0] === "set" && rest[2] === "body" && rest[3] === "--") {
  const d = new DatabaseSync(prof + "/database.sqlite");
  d.prepare("UPDATE notes SET body = ?, updated_time = ? WHERE id = ?").run(rest[4], Date.now(), rest[1]); d.close(); process.exit(0);
}
process.exit(2);
`;

// strip `remove` from a note holding `body` (last edited an hour ago) -> the note's body afterwards
function strip(body, remove) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "lists-strip-")), prof = path.join(dir, "profile");
  try {
    fs.mkdirSync(prof);
    const cli = path.join(dir, "fake-joplin.mjs");
    fs.writeFileSync(cli, FAKE_CLI, {mode: 0o755});
    const d = new DatabaseSync(path.join(prof, "database.sqlite"));
    d.exec("CREATE TABLE notes (id TEXT, title TEXT, body TEXT, parent_id TEXT, updated_time INT, is_conflict INT DEFAULT 0," +
      " conflict_original_id TEXT, deleted_time INT DEFAULT 0, encryption_applied INT DEFAULT 0)");
    d.prepare("INSERT INTO notes (id, title, body, parent_id, updated_time) VALUES (?, 'To watch', ?, '', ?)")
      .run(ID, body, Date.now() - 3600e3);
    execFileSync(process.execPath, ["--no-warnings", LISTS, "strip"], {input: JSON.stringify({notes: [{id: ID, remove}]}),
      env: {...process.env, JOPLIN_DATA: dir, JOPLIN_PROFILE: prof, JOPLIN_BIN: cli}, stdio: ["pipe", "pipe", "pipe"]});
    const out = d.prepare("SELECT body FROM notes WHERE id = ?").get(ID).body;
    d.close();
    return out;
  } finally {
    fs.rmSync(dir, {recursive: true, force: true});
  }
}

test("a line that is there once is deleted, the rest stays as it was", () => {
  assert.equal(strip("# Films\nMade Up One\nMade Up Two\n", ["Made Up One"]), "# Films\nMade Up Two\n");
});

test("a line that is there once with spaces around it is deleted", () => {
  assert.equal(strip("# Films\n  Made Up One \nMade Up Two", ["Made Up One"]), "# Films\nMade Up Two");
});

test("the same line under two headings: neither is deleted", () => {
  const body = "# Films\nMade Up Twice\n\n# Series\nMade Up Twice\n";
  assert.equal(strip(body, ["Made Up Twice"]), body);
});

test("the same line once with spaces around it: neither is deleted, the other planned line goes", () => {
  const body = "# Films\nMade Up Twice\nMade Up Other\n# Series\n  Made Up Twice\t";
  assert.equal(strip(body, ["Made Up Twice", "Made Up Other"]), "# Films\nMade Up Twice\n# Series\n  Made Up Twice\t");
});
