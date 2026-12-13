// Offline compiler adapter. Project code is parsed, never executed. The plugin
// only serves the immutable file snapshot supplied by the core process.
const fs = require('node:fs');
const path = require('node:path').posix;
const esbuild = require(process.argv[2]);
const parser = require('node:module').createRequire(process.argv[2])('@babel/parser');
const { packModel } = require('./web_bundle_model.cjs');

async function main() {
  const input = JSON.parse(fs.readFileSync(0, 'utf8'));
  const files = new Map(Object.entries(input.files).map(([name, data]) => [name, Buffer.from(data, 'base64')]));
  const aliases = Object.entries(input.imports || {}).sort((a, b) => b[0].length - a[0].length);
  const loaders = { '.js': 'js', '.mjs': 'js', '.css': 'css', '.json': 'json' };
  const urlAssets = new Set();
  const modelUrls = new Map();
  const modelSpecifiers = new Map();
  let modelBudget = input.maxBytes;
  const mimeTypes = { '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif',
    '.webp': 'image/webp', '.avif': 'image/avif', '.svg': 'image/svg+xml', '.mp3': 'audio/mpeg',
    '.ogg': 'audio/ogg', '.wav': 'audio/wav', '.mp4': 'video/mp4', '.webm': 'video/webm',
    '.glb': 'model/gltf-binary', '.gltf': 'model/gltf+json', '.json': 'application/json',
    '.wasm': 'application/wasm', '.woff': 'font/woff', '.woff2': 'font/woff2', '.ttf': 'font/ttf', '.otf': 'font/otf' };
  const isModel = name => /\.(?:gltf|glb)$/i.test(name);
  function modelUrl(name) {
    if (!modelUrls.has(name)) {
      const prefix = `data:${mimeTypes[path.extname(name).toLowerCase()]};base64,`;
      const sourceTag = '#rj-model=' + encodeURIComponent(name);
      const bytes = packModel(name, files, urlAssets, mimeTypes, 3 * Math.floor((modelBudget - prefix.length - sourceTag.length) / 4));
      const url = prefix + bytes.toString('base64') + sourceTag;
      modelBudget -= url.length;
      modelUrls.set(name, url);
      urlAssets.add(name);
    }
    return modelUrls.get(name);
  }
  function resolve(specifier, importer, useAliases = true) {
    let name = specifier;
    const alias = useAliases && aliases.find(([key]) => name === key || (key.endsWith('/') && name.startsWith(key)));
    if (alias) name = '/' + alias[1] + name.slice(alias[0].length);
    if (!name.startsWith('.') && !name.startsWith('/')) throw Error(`缺少本地 importmap 映射：${specifier}`);
    const resolved = path.normalize(name.startsWith('/') ? name.slice(1) : path.join(path.dirname(importer), name));
    if (!files.has(resolved)) throw Error(`打包依赖不存在：${resolved}`);
    return resolved;
  }
  function resolveLocalUrl(value, importer) {
    if (/^[a-z][a-z\d+.-]*:|^\/\/|[?#\\]/i.test(value)) throw Error(`资源需要不带查询参数的本地路径：${value}`);
    let decoded;
    try { decoded = decodeURIComponent(value); } catch { throw Error(`资源路径编码无效：${value}`); }
    return resolve(decoded.startsWith('/') || decoded.startsWith('.') ? decoded : './' + decoded, importer, false);
  }
  function inlineModuleUrls(source, importer) {
    const ast = parser.parse(source, { sourceType: 'module', createImportExpressions: true });
    const pending = [ast], replacements = [];
    const reserved = new Set(), modelBindings = new Map();
    while (pending.length) {
      const node = pending.pop();
      if (node.type === 'Identifier' && node.name.startsWith('__rjModel')) reserved.add(node.name);
      if (node.type === 'ImportExpression' && node.source.type !== 'StringLiteral') {
        throw Error(`暂不支持动态计算的 import 路径：${importer}`);
      }
      const [url, base] = node.type === 'NewExpression' ? node.arguments : [];
      if (node.type === 'NewExpression' && node.callee.type === 'Identifier' && node.callee.name === 'URL'
          && node.arguments.length === 2 && base?.type === 'MemberExpression' && !base.computed
          && base.property.name === 'url' && base.object.type === 'MetaProperty'
          && base.object.meta.name === 'import' && base.object.property.name === 'meta') {
        if (url.type !== 'StringLiteral') throw Error(`资源 URL 需要固定路径：${importer}`);
        if (!url.value.startsWith('data:')) {
          const name = resolveLocalUrl(url.value, importer);
          const ext = path.extname(name).toLowerCase();
          if (!mimeTypes[ext]) throw Error(`暂不支持 URL 资源类型：${name}`);
          if (isModel(name)) {
            replacements.push({ start: url.start, end: url.end, model: name });
          } else {
            replacements.push({ start: url.start, end: url.end,
              text: JSON.stringify(`data:${mimeTypes[ext]};base64,${files.get(name).toString('base64')}`) });
            urlAssets.add(name);
          }
        }
      }
      for (const value of Object.values(node)) {
        if (Array.isArray(value)) pending.push(...value.filter(item => item?.type));
        else if (value?.type) pending.push(value);
      }
    }
    let serial = 0;
    for (const edit of replacements.sort((a, b) => b.start - a.start)) {
      if (edit.model && !modelBindings.has(edit.model)) {
        let binding;
        do { binding = '__rjModel' + serial++; } while (reserved.has(binding));
        modelBindings.set(edit.model, binding);
      }
      source = source.slice(0, edit.start) + (edit.text ?? modelBindings.get(edit.model)) + source.slice(edit.end);
    }
    for (const [name, binding] of modelBindings) {
      const specifier = 'ruojing-bundle-model:' + name;
      modelSpecifiers.set(specifier, name);
      source += `\nimport ${binding} from ${JSON.stringify(specifier)};`;
    }
    return source;
  }
  const result = await esbuild.build({
    stdin: { contents: input.entries.map(name => `import ${JSON.stringify('/' + name)};`).join('\n'),
      sourcefile: '__ruojing_bundle_entry__.js', resolveDir: '/' },
    bundle: true, write: false, outdir: 'bundle-output', format: 'esm', platform: 'browser',
    target: 'es2022', charset: 'utf8', legalComments: 'inline', metafile: true, logLevel: 'silent',
    plugins: [{ name: 'project-snapshot', setup(build) {
      build.onResolve({ filter: /.*/ }, args => {
        if (args.path.startsWith('data:') || args.path.startsWith('#')) return { path: args.path, external: true };
        const cssUrl = args.kind === 'url-token' || args.kind === 'import-rule';
        const name = cssUrl ? resolveLocalUrl(args.path, args.importer)
          : modelSpecifiers.get(args.path) ?? resolve(args.path, args.importer || '');
        if (args.kind === 'url-token' && isModel(name)) return { path: modelUrl(name), external: true };
        return { path: name, namespace: 'snapshot' };
      });
      build.onLoad({ filter: /.*/, namespace: 'snapshot' }, args => {
        if (isModel(args.path)) return { contents: modelUrl(args.path), loader: 'text' };
        const bytes = files.get(args.path);
        const loader = loaders[path.extname(args.path).toLowerCase()] || 'dataurl';
        return { contents: loader === 'js' ? inlineModuleUrls(bytes.toString('utf8'), args.path) : bytes, loader };
      });
    } }],
  });
  const external = Object.values(result.metafile.outputs).flatMap(item => item.imports || [])
    .filter(item => item.external && !item.path.startsWith('data:') && !item.path.startsWith('#'));
  if (external.length) throw Error('仍有未打包的依赖：' + external.map(item => item.path).join(', '));
  const code = result.outputFiles.filter(file => file.path.endsWith('.js')).map(file => file.text).join('\n');
  const css = result.outputFiles.filter(file => file.path.endsWith('.css')).map(file => file.text).join('\n');
  const used = [...new Set([...urlAssets, ...Object.keys(result.metafile.inputs)
    .filter(name => name.startsWith('snapshot:')).map(name => name.slice(9))])];
  // Plain string URLs are not module imports. Report them rather than silently
  // claiming that a resource-dependent result is self-contained.
  const assetPattern = /["']((?:\.{0,2}\/)?[^"'\n]+\.(?:png|jpe?g|gif|webp|svg|avif|mp3|ogg|wav|mp4|webm|glb|gltf|wasm|json|woff2?))["']/gi;
  for (const match of code.matchAll(assetPattern)) {
    const candidates = [input.document, ...used].map(source => path.normalize(path.join(path.dirname(source), match[1])));
    if (candidates.some(name => files.has(name))) {
      throw Error(`资源 ${match[1]} 仍通过普通字符串加载；请使用 new URL('资源相对路径', import.meta.url).href 或静态 import 后再打包。`);
    }
  }
  process.stdout.write(JSON.stringify({ code, css, inputs: used, warnings: result.warnings.map(item => item.text) }));
}

main().catch(error => {
  const messages = error.errors?.map(item => item.text) || [error.message];
  process.stdout.write(JSON.stringify({ error: messages.join('\n').slice(0, 2000) }));
  process.exitCode = 1;
});
