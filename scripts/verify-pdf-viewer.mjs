#!/usr/bin/env node
// Compare local preview builds without touching an assignment or running a detector.
import assert from 'node:assert/strict';
import { readFile, readdir } from 'node:fs/promises';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const repos = fileURLToPath(new URL('../repos/', import.meta.url));
const pdf = join(repos, 'meddeid-pdf');
const annotate = join(repos, 'meddeid-annotate');
const source = join(pdf, 'dist');
const browser = join(annotate, 'dist/pdf');
const blazor = join(repos, 'meddeid-dotnet/src/MedDeID.PdfViewer/bin/Release/net10.0/Viewer');

async function json(root, file) {
  return JSON.parse(await readFile(join(root, file), 'utf8'));
}

const taxonomy = 'contracts/taxonomy.json';
const keys = 'config/label-shortcuts.json';
const canonical = await json(join(repos, 'meddeid-core'), taxonomy);
for (const project of [pdf, annotate]) {
  assert.deepEqual(await json(project, taxonomy), canonical, project + ' taxonomy differs from Core');
}
assert.deepEqual(await json(pdf, keys), await json(annotate, keys), 'PDF and Annotate shortcuts differ');

const { name, version } = await json(pdf, 'package.json');
assert.deepEqual(await json(source, 'viewer.json'), { name, version, api: 1 });
const assets = await readdir(join(source, 'assets'));
assert.ok(assets.some(file => file.endsWith('.wasm')), 'Missing PDF WASM');
assert.ok(assets.some(file => file.startsWith('worker-')), 'Missing PDF worker');

async function compare(host, files) {
  for (const file of files) {
    const expected = await readFile(join(source, file));
    const actual = await readFile(join(host, file));
    assert.ok(expected.equals(actual), 'Stale or modified viewer file in ' + join(host, file));
  }
}
const common = ['viewer.json', 'viewer.js', 'viewer.css', ...assets.map(file => join('assets', file))];
await compare(browser, [...common, 'index.html', 'standalone.js']);
await compare(blazor, common);
console.log(name, version, 'matches both hosts, Core taxonomy and Annotate shortcuts.');
