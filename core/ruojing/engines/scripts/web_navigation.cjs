// A virtual JS/TS project. No game imports, plugins, tsconfig or host filesystem lookups.
const { readFileSync } = require('node:fs')
const ts = require(process.argv[2])
const { files, query } = JSON.parse(readFileSync(0, 'utf8'))
const root = '/game/'
const sources = new Map(files.map(([name, text]) => [root + name, ts.ScriptSnapshot.fromString(text)]))
const host = {
  getCompilationSettings: () => ({
    allowJs: true, checkJs: true, noEmit: true, noLib: true, types: [],
    ...(query.impact && {moduleDetection: ts.ModuleDetectionKind.Force}),
    target: ts.ScriptTarget.ESNext, module: ts.ModuleKind.ESNext,
    moduleResolution: ts.ModuleResolutionKind.Bundler, jsx: ts.JsxEmit.Preserve,
  }),
  getScriptFileNames: () => Array.from(sources.keys()),
  getScriptVersion: () => '1',
  getScriptSnapshot: name => sources.get(name),
  getCurrentDirectory: () => root,
  getDefaultLibFileName: () => 'lib.d.ts',
  fileExists: name => sources.has(name),
  readFile: name => {
    const snapshot = sources.get(name)
    return snapshot?.getText(0, snapshot.getLength())
  },
}
const service = ts.createLanguageService(host)
const program = service.getProgram()

function location(fileName, offset) {
  const source = program.getSourceFile(fileName)
  const { line, character } = source.getLineAndCharacterOfPosition(offset)
  const start = source.getLineStarts()[line]
  const end = source.getLineStarts()[line + 1] ?? source.text.length
  const left = Math.max(start, offset - 70)
  const text = source.text.slice(left, Math.min(end, left + 180)).trim().replace(/^[\uDC00-\uDFFF]|[\uD800-\uDBFF]$/g, '')
  return { path: fileName.slice(root.length), line: line + 1, column: character + 1, text }
}

function navigate({ path, line, column, symbol, references, include_definitions, limit }) {
  const name = root + path
  const file = program.getSourceFile(name)
  if (!file) return { unavailable: '没有载入此文件' }
  const lines = file.getLineStarts()
  const offset = lines[line - 1] + column - 1
  const invalid = { error: '请核对源码位置。行和列从 1 开始，列按 UTF-16 计数，须指向标识符。' }
  if (!Number.isInteger(offset) || offset >= (lines[line] ?? file.text.length)) return invalid
  const token = ts.getTokenAtPosition(file, offset)
  if (!ts.isIdentifier(token) || offset < token.getStart(file) || offset >= token.end) return invalid
  if (symbol && token.text !== symbol) return { error: '当前位置的标识符与 symbol 不一致，请重新读取文件。' }
  const resolved = { symbol: token.text }
  const definitions = service.getDefinitionAtPosition(name, offset)?.filter(hit => sources.has(hit.fileName))
  if (!definitions?.length) return { ...resolved, unavailable: '未解析出工程内定义' }
  const key = hit => hit.fileName + ':' + hit.textSpan.start
  const declared = new Set(definitions.map(key))
  const occurrences = references ? service.getReferencesAtPosition(name, offset) : definitions
  if (!occurrences) return { ...resolved, unavailable: '无法解析该位置的引用' }
  const hits = new Map()
  for (const hit of occurrences) {
    if (!sources.has(hit.fileName)) continue
    if (references && !include_definitions && (declared.has(key(hit)) || hit.isDefinition)) continue
    hits.set(key(hit), hit)
  }
  return { ...resolved, total: hits.size, hits: Array.from(hits.values()).slice(0, limit)
    .map(hit => location(hit.fileName, hit.textSpan.start)) }
}

function binding(fn) {
  if (fn.name && ts.isIdentifier(fn.name)) return fn.name
  const owner = fn.parent
  if ((ts.isVariableDeclaration(owner) || ts.isPropertyAssignment(owner)) && ts.isIdentifier(owner.name)) return owner.name
  if (ts.isBinaryExpression(owner) && owner.right === fn) {
    const target = ts.isPropertyAccessExpression(owner.left) ? owner.left.name : owner.left
    if (ts.isIdentifier(target)) return target
  }
}

const paints = new Set(['drawImage', 'fillRect', 'strokeRect', 'fillText', 'strokeText', 'fill', 'stroke',
  'clearRect', 'putImageData', 'drawArrays', 'drawElements'])
const displays = new Set(['textContent', 'innerHTML', 'innerText', 'className', 'hidden'])

// A keyboard shortcut may call the same helper as a click. Only keep registrations
// compatible with the replayed input. They are still clues, not a call stack.
const inputEvents = {
  key: /^key(?:down|up|press)$/,
  click: /^(?:(?:pointer|mouse)(?:down|up|move)|click|dblclick|contextmenu|input|change)$/,
  touch: /^(?:touch(?:start|end|move)|pointer(?:down|up|move)|click|input|change)$/,
}
function inputListeners(inputs) {
  const events = new Map()
  const checker = program.getTypeChecker()
  function remember(fn, event) {
    if (!inputs.some(input => inputEvents[input]?.test(event))) return
    if (ts.isFunctionLike(fn)) events.set(fn, event)
    else if (ts.isIdentifier(fn)) {
      const decl = checker.getSymbolAtLocation(fn)?.valueDeclaration
      const target = decl && ts.isVariableDeclaration(decl) ? decl.initializer : decl
      if (target && ts.isFunctionLike(target)) events.set(target, event)
    }
  }
  function collect(node) {
    if (ts.isCallExpression(node)) {
      const name = ts.isPropertyAccessExpression(node.expression) ? node.expression.name : node.expression
      if (ts.isIdentifier(name) && ['addEventListener', 'on', 'listen'].includes(name.text)) {
        const args = node.arguments
        for (let i = 1; i < args.length; i++) {
          if (ts.isStringLiteralLike(args[i - 1])) remember(args[i], args[i - 1].text)
        }
      }
    } else if (ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.EqualsToken &&
        ts.isPropertyAccessExpression(node.left) && node.left.name.text.startsWith('on')) {
      remember(node.right, node.left.name.text.slice(2))
    }
    ts.forEachChild(node, collect)
  }
  for (const file of program.getSourceFiles()) collect(file)
  return events
}

// Within a function, the innermost matching V8 range wins. Multiple instances
// of the same script can report the same source span with different coverage.
function covered(groups, offset) {
  return groups.some(ranges => {
    let active = true
    for (const [start, end, count] of ranges) {
      if (start <= offset && offset < end) active = count > 0
    }
    return active
  })
}

function clues(fn, field, active, idle) {
  const source = fn.getSourceFile()
  const distinctive = offset => covered(active, offset) && !covered(idle, offset)
  let writeSite = null, displaysOutput = false
  function visit(node) {
    if (ts.isFunctionLike(node)) return
    let left
    if (ts.isBinaryExpression(node) && ts.isAssignmentOperator(node.operatorToken.kind)) left = node.left
    if ((ts.isPrefixUnaryExpression(node) || ts.isPostfixUnaryExpression(node)) &&
        [ts.SyntaxKind.PlusPlusToken, ts.SyntaxKind.MinusMinusToken].includes(node.operator)) left = node.operand
    if (left) {
      const member = ts.isPropertyAccessExpression(left) ? left.name : left
      const offset = member.getStart(source)
      if (ts.isIdentifier(member) && member.text === field && !writeSite && distinctive(offset)) {
        writeSite = location(source.fileName, offset)
      }
      if (member !== left && displays.has(member.text) && distinctive(offset)) displaysOutput = true
    }
    if (ts.isCallExpression(node) && ts.isPropertyAccessExpression(node.expression) &&
        paints.has(node.expression.name.text) && distinctive(node.getStart(source))) displaysOutput = true
    ts.forEachChild(node, visit)
  }
  visit(fn.body)
  return { write_site: writeSite, displays_output: displaysOutput }
}

function describeFunctions({ ranges, field, inputs }) {
  const matches = []
  const listeners = inputListeners(inputs)
  for (const [path, start, end, calls, active, idleCalls, idle] of ranges) {
    const name = root + path
    const source = program.getSourceFile(name)
    if (!source || start < 0 || start >= end || end > source.text.length) continue
    let fn = ts.getTokenAtPosition(source, start)
    while (fn && !ts.isFunctionLike(fn)) fn = fn.parent
    // V8 can start at the argument list of a method. Require the exact closing offset.
    if (!fn?.body || fn.end !== end || start < fn.getStart(source) || start > fn.body.getStart(source)) continue
    const token = binding(fn)
    const offset = token ? token.getStart(source) : fn.getStart(source)
    const evidence = clues(fn, field.split('.').at(-1), active, idle)
    if (idleCalls && !evidence.write_site && !evidence.displays_output) continue
    matches.push({ ...location(name, offset), symbol: token?.text ?? null, calls, idle_calls: idleCalls,
      input_event: listeners.get(fn) ?? null, ...evidence, offset })
  }
  matches.sort((a, b) => Number(!!b.write_site) - Number(!!a.write_site) ||
    Number(b.displays_output) - Number(a.displays_output) || Number(!!b.symbol) - Number(!!a.symbol) ||
    a.calls - b.calls || a.path.localeCompare(b.path) || a.offset - b.offset)
  // Retain the point where input entered the game even when many audio and animation
  // helpers were active. If roles overlap, fill spare positions from the normal order.
  const priorities = [
    matches.find(m => m.write_site),
    matches.find(m => m.displays_output && !m.write_site),
    matches.find(m => m.input_event),
    matches.find(m => m.displays_output && !m.write_site && m.calls > 1),
  ]
  const selected = [...new Set([...priorities.filter(Boolean), ...matches])].slice(0, 3)
  return { matched: matches.length, candidates: selected.map(({ offset, ...item }) => {
    const references = item.symbol ? navigate({ ...item, references: true, limit: 3 }).hits : []
    return { ...item, references: references ?? [] }
  }) }
}

try {
  const result = query.impact
    ? require('./tuning_impact.cjs')(ts, program, query.impact)
    : query.ranges ? describeFunctions(query) : navigate(query)
  process.stdout.write(JSON.stringify(result))
} finally {
  service.dispose()
}
