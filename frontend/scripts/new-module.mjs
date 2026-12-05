#!/usr/bin/env node
/**
 * 生成一个前端模块：复制 `src/modules/_template` → `src/modules/<name>` 并替换占位符。
 *
 *   pnpm new:module wrongbook
 *   pnpm new:module wrongbook --title "错题本"
 *   pnpm new:module wrongbook --title "错题本" --order 40
 *
 * 只用 Node 原生 API（fs/path/url），不引入任何依赖。
 * 生成后不需要改 App.tsx / registry.ts / 导航代码 —— import.meta.glob 会自动发现。
 */
import { existsSync } from 'node:fs';
import { mkdir, readdir, readFile, writeFile } from 'node:fs/promises';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const MODULES_DIR = join(HERE, '..', 'src', 'modules');
const TEMPLATE_DIR = join(MODULES_DIR, '_template');
const DEFAULT_ORDER = 900;
const TEXT_EXTENSIONS = new Set(['.ts', '.tsx', '.js', '.jsx', '.mjs', '.css', '.md', '.json']);

const NAME_RE = /^[a-z][a-z0-9_]{1,30}$/;
/** 已被占用的目录名，避免生成即冲突。 */
const RESERVED = new Set(['auth', 'dashboard', 'questions', 'practice', 'template', 'index']);

function fail(message) {
  console.error(`\n✖ ${message}\n`);
  process.exit(1);
}

function usage() {
  console.log(`
用法：
  pnpm new:module <name> [--title <显示名>] [--order <导航排序>]

示例：
  pnpm new:module wrongbook --title "错题本" --order 40

说明：
  · <name> 必须匹配 ${NAME_RE.source}（小写字母开头，可含数字与下划线）；
  · 生成目录 src/modules/<name>/，包含 index.ts（manifest）、routes.tsx、页面、api.ts、样式；
  · 不需要修改 App.tsx / registry.ts，路由与导航会自动出现。
`);
}

function toPascal(name) {
  return name
    .split('_')
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join('');
}

async function collectFiles(dir) {
  const entries = await readdir(dir, { withFileTypes: true });
  const files = [];
  for (const entry of entries) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) {
      files.push(...(await collectFiles(full)));
    } else if (entry.isFile()) {
      files.push(full);
    }
  }
  return files;
}

function parseArgs(argv) {
  const positional = [];
  let title = null;
  let order = null;

  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === '--title' || arg === '-t') {
      title = argv[index + 1] ?? null;
      index += 1;
    } else if (arg === '--order' || arg === '-o') {
      const raw = argv[index + 1];
      order = raw === undefined ? null : Number(raw);
      index += 1;
    } else if (arg === '--help' || arg === '-h') {
      usage();
      process.exit(0);
    } else if (arg.startsWith('-')) {
      fail(`未知参数：${arg}`);
    } else {
      positional.push(arg);
    }
  }

  return { name: positional[0] ?? null, title, order };
}

async function main() {
  const { name, title, order } = parseArgs(process.argv.slice(2));

  if (name === null) {
    usage();
    process.exit(1);
  }
  if (!NAME_RE.test(name)) {
    fail(`模块名 ${JSON.stringify(name)} 不合法：必须匹配 ${NAME_RE.source}`);
  }
  if (name.startsWith('_')) {
    fail('模块名不能以下划线开头（下划线目录不会被 registry 发现）');
  }
  if (RESERVED.has(name)) {
    fail(`模块名 ${name} 与已有模块/保留名冲突，请换一个`);
  }
  if (!existsSync(TEMPLATE_DIR)) {
    fail(`找不到模板目录：${TEMPLATE_DIR}`);
  }

  const destination = join(MODULES_DIR, name);
  if (existsSync(destination)) {
    fail(`目录已存在：${relative(join(HERE, '..'), destination)}（不会覆盖已有模块）`);
  }

  if (order !== null && (!Number.isFinite(order) || order < 0)) {
    fail(`--order 必须是非负数字，收到：${String(order)}`);
  }

  const pascalName = toPascal(name);
  const displayTitle = (title ?? name).trim() || name;
  const navOrder = order === null ? DEFAULT_ORDER : Math.trunc(order);

  const replacements = [
    ['__module_name__', name],
    ['__ModuleName__', pascalName],
    ['__MODULE_TITLE__', displayTitle],
    ['order: 900', `order: ${navOrder}`],
  ];

  const files = await collectFiles(TEMPLATE_DIR);
  if (files.length === 0) fail('模板目录是空的');

  const created = [];
  for (const source of files) {
    const relativePath = relative(TEMPLATE_DIR, source);
    let targetRelative = relativePath;
    for (const [token, value] of replacements) {
      targetRelative = targetRelative.split(token).join(value);
    }

    const targetPath = join(destination, targetRelative);
    await mkdir(dirname(targetPath), { recursive: true });

    const extension = targetPath.slice(targetPath.lastIndexOf('.'));
    const buffer = await readFile(source);
    if (TEXT_EXTENSIONS.has(extension)) {
      let text = buffer.toString('utf8');
      for (const [token, value] of replacements) {
        text = text.split(token).join(value);
      }
      await writeFile(targetPath, text, 'utf8');
    } else {
      await writeFile(targetPath, buffer);
    }
    created.push(targetRelative);
  }

  const list = created
    .slice()
    .sort()
    .map((file) => `  · src/modules/${name}/${file.split('\\').join('/')}`)
    .join('\n');

  console.log(`
✔ 已创建模块 ${name}（${displayTitle}，nav.order=${navOrder}）
${list}

下一步：
  1. 改 src/modules/${name}/api.ts —— 把 listDemoItems 换成真实接口；
  2. 改 src/modules/${name}/${pascalName}Page.tsx —— 页面内容与三件套；
  3. 按需调 index.ts 的 nav / requiresAuth / requiresSpace；
  4. pnpm typecheck && pnpm build。

路由已自动挂到 /${name}，导航已自动出现在 registry.navItems —— 不需要改 App.tsx。
`);
}

main().catch((error) => {
  fail(error instanceof Error ? error.message : String(error));
});