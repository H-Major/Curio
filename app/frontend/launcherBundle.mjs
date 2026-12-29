import { Buffer } from 'node:buffer';
import { spawn } from 'node:child_process';
import { createHash, randomUUID } from 'node:crypto';
import {
  existsSync,
  lstatSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  renameSync,
  rmSync,
  rmdirSync,
  unlinkSync,
  writeFileSync,
} from 'node:fs';
import { join } from 'node:path';
import process from 'node:process';
import { setTimeout as delay } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';

const frontend = fileURLToPath(new URL('.', import.meta.url));
const mode = { NODE_ENV: 'production', VITE_API_BASE_URL: '', VITE_USE_MOCK: 'false' };
const receipt = '.curio.json';
const digest = (bytes) => createHash('sha256').update(bytes).digest('hex');

function* filesIn(root, name) {
  const path = join(root, name);
  const stat = lstatSync(path);
  if (stat.isDirectory()) {
    for (const file of readdirSync(path).sort())
      yield* filesIn(root, name ? name + '/' + file : file);
  } else if (stat.isFile()) {
    yield name;
  } else {
    throw new Error('前端文件不能是符号链接或特殊文件');
  }
}

export function fingerprint(root) {
  const hash = createHash('sha256');
  hash.update(JSON.stringify([mode, process.version, process.platform, process.arch]));
  const inputs = [
    'src',
    'public',
    'index.html',
    'vite.config.ts',
    'vitePublicDomains.ts',
    'pageShell.mjs',
    'productionReceipt.ts',
    'publicAssets.json',
    'build-launcher.mjs',
    'launcherBundle.mjs',
    'package.json',
    'pnpm-lock.yaml',
    ...readdirSync(root)
      .filter((name) => /^tsconfig.*\.json$/.test(name))
      .sort(),
  ];
  for (const input of inputs) {
    for (const file of filesIn(root, input)) {
      hash.update(JSON.stringify([file, digest(readFileSync(join(root, file)))]));
    }
  }
  for (const tool of ['vite', '@vitejs/plugin-vue', '@tailwindcss/vite', 'tailwindcss']) {
    hash.update(readFileSync(join(root, 'node_modules', tool, 'package.json')));
  }
  return hash.digest('hex');
}

function buildProduction(root, directory, signal) {
  const env = { ...mode };
  for (const key of ['PATH', 'HOME', 'USERPROFILE', 'SystemRoot', 'TEMP', 'TMP', 'TMPDIR']) {
    if (process.env[key]) env[key] = process.env[key];
  }
  return new Promise((resolve, reject) => {
    const child = spawn(process.execPath, ['build-launcher.mjs', directory], {
      cwd: root,
      env,
      signal,
      windowsHide: true,
      stdio: ['ignore', 'inherit', 'inherit'],
    });
    const interrupt = () => {
      process.exitCode = 130;
      child.kill();
    };
    // Once serving, Vite owns shutdown. Wait for the child to exit before cleanup.
    if (!signal) {
      process.once('SIGINT', interrupt);
      process.once('SIGTERM', interrupt);
    }
    let failure;
    child.once('error', (error) => (failure = error));
    child.once('close', (code) => {
      process.off('SIGINT', interrupt);
      process.off('SIGTERM', interrupt);
      if (failure) reject(failure);
      else if (code === 0) resolve();
      else reject(new Error('构建进程未成功退出'));
    });
  });
}

// Read once, verify all outputs including dynamic imports, then serve the verified
// bytes. Running servers never reopen cache paths, even during a rebuild or cleanup.
function snapshot(directory, id, create = false) {
  const files = new Map();
  const checksums = {};
  for (const name of filesIn(directory, '')) {
    if (name === receipt) continue;
    const bytes = readFileSync(join(directory, name));
    const hash = digest(bytes);
    checksums[name] = hash;
    files.set(name, { bytes, hash });
  }
  const encoded = JSON.stringify({ id, mode, checksums });
  if (!create && readFileSync(join(directory, receipt), 'utf8') !== encoded) {
    throw new Error('前端构建校验失败');
  }
  const manifest = JSON.parse(files.get('.vite/manifest.json').bytes.toString());
  const entry = manifest['index.html'];
  const html = files.get('index.html').bytes.toString();
  if (
    !entry?.isEntry ||
    !html.includes('/' + entry.file) ||
    !entry.css?.length ||
    !entry.css.every((path) => html.includes('/' + path)) ||
    !files.has('favicon.svg')
  ) {
    throw new Error('前端入口不完整');
  }
  for (const item of Object.values(manifest)) {
    const outputs = [item.file, ...(item.css ?? []), ...(item.assets ?? [])];
    const imports = [...(item.imports ?? []), ...(item.dynamicImports ?? [])];
    if (outputs.some((file) => !files.has(file)) || imports.some((key) => !manifest[key])) {
      throw new Error('前端构建缺少分块或静态资源');
    }
  }
  if (create) writeFileSync(join(directory, receipt), encoded);
  // Public files can change without changing any module URL. Bind the HTML
  // validator to the actual outputs, independent of source-only changes.
  const version = digest(JSON.stringify(checksums));
  const meta = `<meta name="curio-bundle" content="${version}">`;
  const bytes = Buffer.from(html.replace(/<head\b[^>]*>/i, '$&' + meta));
  files.set('index.html', { bytes, hash: digest(bytes) });
  return { files, version };
}

function alive(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch (error) {
    return error.code !== 'ESRCH';
  }
}

// Rename a nonempty directory so two launchers cannot publish at the same time.
// Remove only a dead owner's unique file, never a successor's lock.
async function acquire(cache, signal) {
  const lock = join(cache, '.preparing');
  const owner = process.pid + '-' + randomUUID();
  const claim = join(cache, '.claim-' + owner);
  mkdirSync(claim);
  writeFileSync(join(claim, owner), '');
  try {
    for (;;) {
      try {
        renameSync(claim, lock);
        return () => {
          renameSync(lock, claim);
          rmSync(claim, { recursive: true, force: true });
        };
      } catch (error) {
        if (!['ENOTEMPTY', 'EEXIST', 'EPERM', 'EACCES'].includes(error.code)) throw error;
        try {
          const [name] = readdirSync(lock);
          if (name && !/^\d+-[\da-f-]+$/.test(name)) throw new Error('前端构建锁无效');
          if (!name || !alive(Number(name.split('-')[0]))) {
            if (name) unlinkSync(join(lock, name));
            rmdirSync(lock);
          }
        } catch (race) {
          if (race.code === 'ENOENT' && ['EACCES', 'EPERM'].includes(error.code)) throw error;
          if (!['ENOENT', 'ENOTEMPTY'].includes(race.code)) throw race;
        }
        await delay(100, undefined, { signal });
      }
    }
  } finally {
    rmSync(claim, { recursive: true, force: true });
  }
}

function cleanOld(cache, id) {
  const recent = [];
  for (const name of readdirSync(cache)) {
    if (name === id) continue;
    const path = join(cache, name);
    const abandoned = /^\.build-(\d+)-[\da-f-]+$/.exec(name);
    if (abandoned && !alive(Number(abandoned[1]))) rmSync(path, { recursive: true, force: true });
    if (!/^[0-9a-f]{64}$/.test(name)) continue;
    const stat = lstatSync(path);
    if (stat.isDirectory() && existsSync(join(path, receipt))) {
      recent.push({ path, name, time: stat.mtimeMs });
    }
  }
  // Frequent saves must not accumulate a week of multi-megabyte builds.
  recent.sort((a, b) => b.time - a.time);
  for (const [index, { path, name, time }] of recent.entries()) {
    if (index < 4 && Date.now() - time < 7 * 86400000) continue;
    if (JSON.parse(readFileSync(join(path, receipt), 'utf8')).id === name) {
      rmSync(path, { recursive: true });
    }
  }
}

export async function prepareBundle({
  root = frontend,
  cache = join(root, '../dist/frontend'),
  build = buildProduction,
  reuseOnly = false,
  currentId,
  signal,
} = {}) {
  mkdirSync(cache, { recursive: true });
  const release = await acquire(cache, signal);
  const temp = join(cache, '.build-' + process.pid + '-' + randomUUID());
  try {
    const id = fingerprint(root);
    if (id === currentId) return;
    const directory = join(cache, id);
    try {
      cleanOld(cache, id);
    } catch {
      // An old, locked or unrecognized directory must not block startup.
    }
    if (existsSync(directory)) {
      try {
        return { id, ...snapshot(directory, id), reused: true };
      } catch {
        // Repair incomplete entries in a private directory before publishing.
      }
    }
    if (reuseOnly) throw new Error('准备好的前端版本已变化');
    mkdirSync(temp);
    await build(root, temp, signal);
    signal?.throwIfAborted();
    if (fingerprint(root) !== id) throw new InputsChanged('构建期间前端源文件已更新');
    const bundle = snapshot(temp, id, true);
    if (existsSync(directory)) {
      const backup = temp + '-bad';
      renameSync(directory, backup);
      try {
        renameSync(temp, directory);
      } catch (error) {
        renameSync(backup, directory);
        throw error;
      }
      try {
        rmSync(backup, { recursive: true, force: true });
      } catch {
        // A later startup will remove this abandoned private directory.
      }
    } else {
      renameSync(temp, directory);
    }
    return { id, ...bundle, reused: false };
  } finally {
    release();
    rmSync(temp, { recursive: true, force: true });
  }
}

export class InputsChanged extends Error {}
