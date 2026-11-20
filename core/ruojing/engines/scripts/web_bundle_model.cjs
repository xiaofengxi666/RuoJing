const path = require('node:path').posix;

function dependencyPath(model, uri) {
  let decoded;
  try { decoded = decodeURIComponent(uri); } catch { throw Error(`模型 ${model} 的资源路径编码无效：${uri.slice(0, 160)}`); }
  const name = path.join(path.dirname(model), decoded);
  if (!decoded || decoded.trim() !== decoded || /[?#]/.test(uri) || /^[a-z][a-z\d+.-]*:|^\/|[\\\x00-\x1f\x7f]/i.test(decoded)
      || name === '..' || name.startsWith('../')) {
    throw Error(`模型 ${model} 仅支持工程内的相对资源路径：${uri.slice(0, 160)}`);
  }
  return name;
}

function glbJsonEnd(bytes, name) {
  const invalid = () => Error(`模型 ${name} 不是完整的 GLB 2 文件`);
  if (bytes.length < 20 || bytes.readUInt32LE(0) !== 0x46546c67 || bytes.readUInt32LE(4) !== 2
      || bytes.readUInt32LE(8) !== bytes.length || bytes.readUInt32LE(16) !== 0x4e4f534a) throw invalid();
  for (let offset = 12; offset < bytes.length;) {
    if (offset + 8 > bytes.length) throw invalid();
    const length = bytes.readUInt32LE(offset);
    offset += 8 + length;
    if (length % 4 || offset > bytes.length) throw invalid();
  }
  return 20 + bytes.readUInt32LE(12);
}

function packModel(name, files, used, mimeTypes, maxBytes) {
  const source = files.get(name);
  const binary = path.extname(name).toLowerCase() === '.glb';
  const jsonEnd = binary ? glbJsonEnd(source, name) : source.length;
  let model;
  try { model = JSON.parse(source.toString('utf8', binary ? 20 : 0, jsonEnd).replace(/^\uFEFF/, '')); }
  catch { throw Error(`模型 ${name} 的 glTF JSON 无法读取`); }
  if (!model || typeof model !== 'object' || Array.isArray(model)) throw Error(`模型 ${name} 缺少 glTF 对象`);

  let embeddedBytes = 0;
  const sizeError = () => Error(`内嵌模型 ${name} 后超过单文件体积上限，请减少资产或使用目录发布。`);
  for (const field of ['buffers', 'images']) {
    const items = model[field] ?? [];
    if (!Array.isArray(items)) throw Error(`模型 ${name} 的 ${field} 不是数组`);
    for (const item of items) {
      if (!item || typeof item !== 'object') throw Error(`模型 ${name} 的 ${field} 条目无效`);
      if (!Object.hasOwn(item, 'uri')) continue;
      if (typeof item.uri !== 'string') throw Error(`模型 ${name} 的 ${field} 资源路径不是字符串`);
      if (/^data:/i.test(item.uri)) continue;
      const dependency = dependencyPath(name, item.uri);
      const bytes = files.get(dependency);
      if (!bytes) throw Error(`模型 ${name} 缺少本地资源：${dependency}`);
      const mime = field === 'buffers' ? 'application/octet-stream' : (item.mimeType || mimeTypes[path.extname(dependency).toLowerCase()]);
      if (field === 'images' && !['image/png', 'image/jpeg', 'image/webp', 'image/avif'].includes(mime)) {
        throw Error(`模型 ${name} 的贴图格式不受支持：${dependency}`);
      }
      const prefix = `data:${mime};base64,`;
      embeddedBytes += prefix.length + 4 * Math.ceil(bytes.length / 3);
      if (embeddedBytes > maxBytes) throw sizeError();
      item.uri = prefix + bytes.toString('base64');
      used.add(dependency);
    }
  }
  if (!embeddedBytes) {
    if (source.length > maxBytes) throw sizeError();
    return source;
  }
  const json = Buffer.from(JSON.stringify(model));
  const padded = Math.ceil(json.length / 4) * 4;
  const length = binary ? 20 + padded + source.length - jsonEnd : json.length;
  if (length > maxBytes) throw sizeError();
  if (!binary) return json;
  const output = Buffer.alloc(length, 0x20);
  source.copy(output, 0, 0, 20);
  output.writeUInt32LE(length, 8);
  output.writeUInt32LE(padded, 12);
  json.copy(output, 20);
  source.copy(output, 20 + padded, jsonEnd);
  return output;
}

module.exports = { packModel };
