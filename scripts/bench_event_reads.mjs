import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { DatabaseSync } from 'node:sqlite';

const { queries, limit, warmup, sqlite } = JSON.parse(readFileSync(0, 'utf8'));
assert.equal(process.versions.sqlite, sqlite, 'SQLite version mismatch');
const db = new DatabaseSync(process.argv[2], { readOnly: true });

function read(statement, { name, params, after }) {
  let rows = statement.all(...params);
  for (const row of rows) {
    row.payload = JSON.parse(row.payload);
    row.metadata = JSON.parse(row.metadata);
  }
  if (name === 'full') {
    rows = rows.filter((row) => row.type !== 'assistant_delta' && row.sequence > after);
  }
  const page = rows.slice(0, limit);
  return [page, page.at(-1)?.sequence ?? after, rows.length > limit];
}

const results = queries.map((query) => {
  const statement = db.prepare(query.sql);
  const samples = [];
  for (let i = 0; i < warmup + query.count; i++) {
    const start = process.hrtime.bigint();
    const result = read(statement, query);
    const elapsed = Number(process.hrtime.bigint() - start) / 1e6;
    // SQLite rows have a null prototype. Compare their JSON values outside timing.
    assert.deepEqual(JSON.parse(JSON.stringify(result)), query.expected);
    if (i >= warmup) samples.push(elapsed);
  }
  return samples;
});
db.close();
process.stdout.write(JSON.stringify(results));
