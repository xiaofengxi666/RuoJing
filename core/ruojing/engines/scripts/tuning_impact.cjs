// Analyse the virtual TS program only. The game, its dependencies and config are never executed.
const path = require('node:path').posix

module.exports = function tuningImpact(ts, program, { parameter, before, after, origins = {}, interfacesOnly = false, world, catalog, forecast }) {
  const checker = program.getTypeChecker()
  const sources = program.getSourceFiles()
  const warnings = new Set()
  const reads = []
  const uses = new Map()
  const reassigned = new Set()
  const inspect = new Map()
  const originsOf = new Map()
  const comparisons = {
    '>=': (a,b) => a >= b, '<=': (a,b) => a <= b, '>': (a,b) => a > b, '<': (a,b) => a < b,
    '===': (a,b) => a === b, '!==': (a,b) => a !== b, '==': (a,b) => a === b, '!=': (a,b) => a !== b
  }
  const walk = (node, fn) => { fn(node); ts.forEachChild(node, child => walk(child, fn)) }
  const unwrap = node => {
    while (node && (ts.isParenthesizedExpression(node) || ts.isAsExpression(node) ||
        ts.isNonNullExpression(node) || ts.isAwaitExpression(node))) node = node.expression
    return node
  }
  function symbol(node) {
    if (!node || !ts.isIdentifier(node)) return
    return ts.isShorthandPropertyAssignment(node.parent)
      ? checker.getShorthandAssignmentValueSymbol(node.parent) : checker.getSymbolAtLocation(node)
  }
  function member(node) {
    if (ts.isPropertyAccessExpression(node)) return node.name.text
    if (ts.isElementAccessExpression(node) && ts.isStringLiteralLike(node.argumentExpression)) return node.argumentExpression.text
  }
  function position(node) {
    const file = node.getSourceFile()
    const name = file.fileName.slice('/game/'.length)
    const origin = Object.hasOwn(origins, name) ? origins[name] : null
    const {line, character} = file.getLineAndCharacterOfPosition(node.getStart(file))
    return {path: origin?.path ?? name, line: line + (origin?.line ?? 1),
      column: character + (line === 0 ? origin?.column ?? 1 : 1)}
  }
  // Only literal names and statically visible payload keys are contracts. Never run project code.
  if (interfacesOnly) {
    const bindings = new Set()
    const payload = node => {
      if (!node) return []
      node = unwrap(node)
      if (ts.isIdentifier(node)) {
        const decl = symbol(node)?.valueDeclaration
        if (decl && ts.isVariableDeclaration(decl) && decl.initializer) node = unwrap(decl.initializer)
      }
      if (!ts.isObjectLiteralExpression(node)) return null
      return node.properties.map(prop => prop.name?.text ?? null).sort()
    }
    const invalid = []
    for (const file of sources) {
      if (file.parseDiagnostics.length) { invalid.push(position(file).path); continue }
      walk(file, node => {
        if (!node.arguments?.length || !ts.isStringLiteralLike(node.arguments[0])) return
        const [name, arg] = node.arguments
        const target = node.expression
        const id = ts.isIdentifier(target) ? target.text : member(target)
        let kind, keys
        if (ts.isNewExpression(node) && id === 'CustomEvent') {
          kind = 'event'
          const detail = arg && ts.isObjectLiteralExpression(arg) && arg.properties.find(p => p.name?.text === 'detail')
          keys = detail ? payload(detail.initializer ?? detail.name) : arg ? null : []
        } else if (ts.isCallExpression(node) && id === '__ruojingResolveRule') {
          kind = 'rule'
          keys = payload(arg)
        } else if (ts.isCallExpression(node) && id === 'addEventListener') {
          kind = 'listener'
          keys = []
        } else return
        bindings.add(JSON.stringify([position(node).path, kind, name.text, keys]))
      })
    }
    if (bindings.size > 512) return {unavailable:'事件和规则接口超过比对上限'}
    return {bindings:[...bindings].sort().map(item => JSON.parse(item)), invalid}
  }
  function warning(node, message) {
    if (warnings.size >= 12) return
    const pos = position(node)
    warnings.add(pos.path + ':' + pos.line + ' · ' + message)
  }
  const modulePath = (node, spec) => spec.startsWith('.')
    ? path.resolve(path.dirname(node.getSourceFile().fileName), spec) : ''
  function kit(node, name, file) {
    const spec = symbol(node)?.declarations?.[0]
    if (!spec || !ts.isImportSpecifier(spec) || (spec.propertyName ?? spec.name).text !== name) return false
    const mod = spec.parent.parent.parent.moduleSpecifier
    return modulePath(spec, mod.text) === '/game/vendor/' + file
  }
  // JS property assignments can give an otherwise undeclared global an inferred Identifier declaration.
  const builtin = (node, name) => ts.isIdentifier(node) && node.text === name &&
    !symbol(node)?.declarations?.some(d => !ts.isIdentifier(d))
  const rootTuning = node => node && ts.isStringLiteralLike(node) && ['tuning.json','./tuning.json','/tuning.json'].includes(node.text)
  const element = (kind, prop) => {
    if (kind === 'document' && prop === 'parameters') return 'array'
    if (kind === 'kit' && prop === 'tuning') return 'values'
    if (kind === 'row' && ['id','value'].includes(prop)) return prop
  }

  // Track origins through lexical declarations, including destructured arrow parameters.
  // Matching the spelling "config" or "tuning" alone would conflate unrelated objects.
  function parameterKind(decl) {
    const fn = decl.parent, call = fn.parent
    if (fn.parameters[0] !== decl) return
    if (ts.isCallExpression(call) && call.arguments[0] === fn) {
      const method = member(call.expression)
      if (method === 'then') return origin(call.expression.expression)
      if (method === 'map' && origin(call.expression.expression) === 'array') return 'row'
    }
    const prop = ts.isMethodDeclaration(fn) ? fn : call
    if (!ts.isPropertyAssignment(prop) && !ts.isMethodDeclaration(prop)) return
    const setup = prop.parent.parent
    if (prop.name.getText() === 'init' && ts.isCallExpression(setup) &&
        kit(setup.expression, 'bootstrapGame', 'ruojing-bootstrap.js')) return 'kit'
  }
  function declared(decl) {
    if (!decl) return
    if (ts.isImportClause(decl) && modulePath(decl, decl.parent.moduleSpecifier.text) === '/game/tuning.json') return 'document'
    if (ts.isImportSpecifier(decl) || ts.isImportClause(decl)) {
      const imported = symbol(decl.name)
      if (imported?.flags & ts.SymbolFlags.Alias) {
        const target = checker.getAliasedSymbol(imported).valueDeclaration
        if (target && ts.isVariableDeclaration(target)) return origin(target.name)
      }
    }
    if (ts.isBindingElement(decl) && ts.isObjectBindingPattern(decl.parent) && !decl.dotDotDotToken)
      return element(declared(decl.parent.parent), (decl.propertyName ?? decl.name).text)
    if (ts.isVariableDeclaration(decl)) return origin(decl.initializer)
    if (ts.isParameter(decl)) return parameterKind(decl)
  }
  function origin(raw) {
    const node = unwrap(raw)
    if (!node) return
    if (ts.isIdentifier(node)) {
      const key = symbol(node)
      if (!key) return
      if (!originsOf.has(key)) {
        originsOf.set(key, undefined) // Stop self-referencing initializers.
        const source = declared(key.valueDeclaration ?? key.declarations?.[0])
        if (source && reassigned.has(key)) warning(node,'加载参数的变量被重新赋值，需核对实际来源。')
        else originsOf.set(key, source)
      }
      return originsOf.get(key)
    }
    if (member(node)) return element(origin(node.expression), member(node))
    if (!ts.isCallExpression(node)) return
    const fn = node.expression, arg = node.arguments[0]
    if (builtin(fn,'fetch') && rootTuning(arg)) return 'response'
    if (kit(fn, 'loadTuning', 'ruojing-production.js') && (!arg || rootTuning(arg) || builtin(arg,'undefined'))) return 'values'
    if (kit(fn, 'loadStarter', 'ruojing-starters/game.js') || kit(fn, 'bootstrapGame', 'ruojing-bootstrap.js')) return 'kit'
    if (member(fn) === 'json' && origin(fn.expression) === 'response') return 'document'
    if (member(fn) === 'then' && arg && ts.isArrowFunction(arg)) return origin(arg.body)
    if (member(fn) === 'fromEntries' && builtin(fn.expression,'Object') && arg && ts.isCallExpression(arg) &&
        member(arg.expression) === 'map' && origin(arg.expression.expression) === 'array') {
      const mapper = arg.arguments[0]
      const pair = mapper && ts.isArrowFunction(mapper) && unwrap(mapper.body)
      if (pair && ts.isArrayLiteralExpression(pair) && pair.elements.length === 2 &&
          origin(pair.elements[0]) === 'id' && origin(pair.elements[1]) === 'value') return 'values'
    }
  }

  function threshold(node) {
    while (ts.isParenthesizedExpression(node.parent) || ts.isAsExpression(node.parent)) node = node.parent
    const parent = node.parent
    if (!ts.isBinaryExpression(parent)) return null
    const operator = parent.operatorToken.getText()
    if (!Object.hasOwn(comparisons,operator)) return null
    const left = parent.left === node
    const other = unwrap(left ? parent.right : parent.left)
    const negative = ts.isPrefixUnaryExpression(other) && other.operator === ts.SyntaxKind.MinusToken
    const literal = negative ? other.operand : other
    if (!ts.isNumericLiteral(literal)) return null
    const limit = Number(literal.text) * (negative ? -1 : 1)
    if (!Number.isFinite(limit)) return null
    if (catalog) return { operator, limit, reversed: !left }
    const test = value => left ? comparisons[operator](value,limit) : comparisons[operator](limit,value)
    return {expression: left ? parameter+' '+operator+' '+limit : limit+' '+operator+' '+parameter,
      before: test(before), after: test(after)}
  }

  // Index references by symbol. Link only to fields that a supported inspect hook actually exposes.
  function expose(node, phaseOnly = false) {
    node = unwrap(node)
    if (!node) return
    if (ts.isObjectLiteralExpression(node)) {
      for (const prop of node.properties) {
        if (!ts.isShorthandPropertyAssignment(prop) && !ts.isPropertyAssignment(prop)) continue
        const field = prop.name.text
        if (!field || field.length > 128 || phaseOnly && field !== 'phase') continue
        const value = ts.isShorthandPropertyAssignment(prop) ? prop.name : unwrap(prop.initializer)
        inspect.set(value, field)
      }
    } else if (!phaseOnly && ts.isIdentifier(node)) inspect.set(node,'')
  }
  function exposedReturns(fn, phaseOnly = false) {
    if (world && fn && ts.isIdentifier(fn)) {
      const decl = symbol(fn)?.valueDeclaration
      fn = decl && ts.isVariableDeclaration(decl) ? unwrap(decl.initializer) : decl
    }
    if (!fn || !ts.isFunctionLike(fn) || !fn.body) return
    if (!ts.isBlock(fn.body)) return expose(fn.body, phaseOnly)
    const visit = node => {
      if (ts.isReturnStatement(node)) expose(node.expression, phaseOnly)
      else if (!ts.isFunctionLike(node)) ts.forEachChild(node, visit)
    }
    visit(fn.body)
  }
  function indexInspector(node) {
    if (ts.isCallExpression(node) && node.arguments.length && ts.isObjectLiteralExpression(node.arguments[0])) {
      // The bundled starter's apply() exports step/tick's returned phase as mode.
      const starter = kit(node.expression, 'mount', 'ruojing-starters/game.js')
      if (!starter && !kit(node.expression, 'bootstrapGame', 'ruojing-bootstrap.js')) return
      for (const prop of node.arguments[0].properties) {
        const name = prop.name?.text
        const fn = ts.isMethodDeclaration(prop) ? prop : prop.initializer
        if (name === 'inspect') exposedReturns(fn)
        else if (starter && (name === 'step' || name === 'tick')) exposedReturns(fn, true)
      }
      return
    }
    if (!ts.isBinaryExpression(node) || node.operatorToken.kind !== ts.SyntaxKind.EqualsToken ||
        member(node.left) !== '__ruojingInspect' || !['window','globalThis'].some(name => builtin(node.left.expression,name))) return
    exposedReturns(unwrap(node.right))
  }
  function index(node) {
    indexInspector(node)
    if (world && !parameter) return
    if (ts.isIdentifier(node)) {
      const key = symbol(node)
      if (key) {
        if (!uses.has(key)) uses.set(key,[])
        uses.get(key).push(node)
      }
    }
    if (ts.isBindingElement(node) && ts.isObjectBindingPattern(node.parent) && !node.dotDotDotToken &&
        (node.propertyName ?? node.name).text === parameter && declared(node.parent.parent) === 'values') {
      if (reads.length < 100) reads.push(node)
      else warning(node,'读取位置超过展示上限，须补查其余代码。')
    }
    if (!ts.isPropertyAccessExpression(node) && !ts.isElementAccessExpression(node)) return
    const prop = member(node)
    if (prop && prop !== parameter) return
    if (origin(node.expression) !== 'values') return
    if (!prop) {
      warning(node,'参数键为动态表达式，需核对实际读写。')
      return
    }
    if (ts.isBinaryExpression(node.parent) && node.parent.left === node &&
        node.parent.operatorToken.kind === ts.SyntaxKind.EqualsToken) {
      warning(node,'运行中会重写该参数，需复查实际值。')
      return
    }
    if (reads.length < 100) reads.push(node)
    else warning(node,'读取位置超过展示上限，须补查其余代码。')
  }

  // Follow local value dependencies. These are possible paths, never a verdict on actual gameplay.
  function effects(read) {
    const fields = new Set(), rules = new Set(), seen = new Set(), expanded = new Set()
    const queue = [read]
    function use(target) {
      if (!target) return
      const key = symbol(target)
      if (!key || expanded.has(key)) return
      expanded.add(key)
      for (const ref of uses.get(key) ?? []) {
        if (queue.length > 4000) break
        if (ref === target || seen.has(ref) || ref.parent.name === ref && !ts.isShorthandPropertyAssignment(ref.parent)) continue
        if (ts.isBinaryExpression(ref.parent) && ref.parent.left === ref &&
            ref.parent.operatorToken.kind === ts.SyntaxKind.EqualsToken) continue
        queue.push(ref)
      }
    }
    function assign(target) {
      if (ts.isIdentifier(target)) return use(target)
      if (!member(target)) return
      if (member(target).length > 128) return warning(target,'状态字段过长，需手工检查。')
      for (const ref of uses.get(symbol(target.expression)) ?? []) {
        if (queue.length > 4000) break
        if (inspect.has(ref)) fields.add([inspect.get(ref),member(target)].filter(Boolean).join('.'))
        if (ref !== target.expression && member(ref.parent) === member(target)) queue.push(ref.parent)
      }
    }
    function flow(node) {
      if (ts.isBindingElement(node)) return use(node.name)
      for (let n = node; n?.parent; n = n.parent) {
        if (inspect.has(n)) {
          if (inspect.get(n)) fields.add(inspect.get(n))
          return
        }
        const p = n.parent
        if (ts.isVariableDeclaration(p)) return use(p.name)
        if (ts.isBinaryExpression(p) && ts.isAssignmentOperator(p.operatorToken.kind)) {
          if (p.right === n) assign(p.left)
          return
        }
        if (ts.isCallExpression(p)) {
          if (member(p.expression) === '__ruojingResolveRule' &&
              ['window','globalThis'].some(name => builtin(p.expression.expression, name)) &&
              p.arguments[0] && ts.isStringLiteralLike(p.arguments[0]))
            rules.add(p.arguments[0].text.slice(0,80))
          const decl = symbol(p.expression)?.valueDeclaration
          const fn = decl && ts.isVariableDeclaration(decl) ? decl.initializer : decl
          if (fn && ts.isFunctionLike(fn)) use(fn.parameters[p.arguments.indexOf(n)]?.name)
        }
        if (ts.isIfStatement(p) && n === p.expression) {
          for (const branch of [p.thenStatement, p.elseStatement]) if (branch)
            walk(branch, child => {
              if (ts.isBinaryExpression(child) && ts.isAssignmentOperator(child.operatorToken.kind)) assign(child.left)
            })
          return
        }
        if (ts.isStatement(p) || ts.isFunctionLike(p)) return
      }
    }
    for (let i = 0; i < queue.length; i++) {
      if (i >= 1000 || queue.length > 4000) { warning(read,'局部依赖过多，追踪未完成。'); break }
      if (!seen.has(queue[i])) { seen.add(queue[i]); flow(queue[i]) }
    }
    if (fields.size > 32 || rules.size > 32) warning(read,'依赖关系过多，仅显示部分结果。')
    return {fields:[...fields].sort().slice(0,32),rules:[...rules].sort().slice(0,32)}
  }

  const scripts = sources.filter(file => {
    if (!file.parseDiagnostics.length) return true
    warning(file,'脚本语法不完整，已跳过。')
    return false
  })
  for (const file of scripts) walk(file, node => {
    if (ts.isBinaryExpression(node) && ts.isAssignmentOperator(node.operatorToken.kind) && ts.isIdentifier(node.left))
      reassigned.add(symbol(node.left))
  })
  if (catalog) {
    // Resolve all numeric candidates in one program. A constant's uses must
    // resolve to that declaration, including when a local variable shadows it.
    const constants = new Map(), params = new Map()
    const normalize = name => name.replace(/([a-z0-9])([A-Z])/g, '$1_$2').toLowerCase()
    for (const id of catalog.parameters) params.set(id, { name: id, sites: [] })
    for (const file of scripts) {
      for (const stmt of file.statements) {
        if (!ts.isVariableStatement(stmt) || !(stmt.declarationList.flags & ts.NodeFlags.Const)) continue
        for (const decl of stmt.declarationList.declarations) {
          if (!ts.isIdentifier(decl.name) || !catalog.names.includes(normalize(decl.name.text))) continue
          const key = symbol(decl.name), init = unwrap(decl.initializer)
          if (!key || !init || reassigned.has(key)) continue
          const minus = ts.isPrefixUnaryExpression(init) && init.operator === ts.SyntaxKind.MinusToken
          const value = minus ? init.operand : init
          if (!ts.isNumericLiteral(value) || !Number.isFinite(Number(value.text))) continue
          if (constants.size >= 64) { warning(decl, '常量过多，仅展示部分来源。'); continue }
          constants.set(key, { name: decl.name.text, id: normalize(decl.name.text), value: Number(value.text) * (minus ? -1 : 1),
            sites: [{ ...position(decl.name), kind: 'declaration', comparison: null }] })
        }
      }
    }
    for (const file of scripts) walk(file, node => {
      let row, token = node
      if (ts.isIdentifier(node)) {
        row = constants.get(symbol(node))
        if (node.parent.name === node && !ts.isShorthandPropertyAssignment(node.parent)) return
      } else if (ts.isBindingElement(node) && ts.isObjectBindingPattern(node.parent) && !node.dotDotDotToken) {
        token = node.propertyName ?? node.name
        if (params.has(token.text) && declared(node.parent.parent) === 'values') row = params.get(token.text)
      } else if (ts.isPropertyAccessExpression(node) || ts.isElementAccessExpression(node)) {
        const name = member(node)
        if (!params.has(name) || origin(node.expression) !== 'values') return
        if (ts.isBinaryExpression(node.parent) && node.parent.left === node &&
            ts.isAssignmentOperator(node.parent.operatorToken.kind)) return
        row = params.get(name)
        token = node.name ?? node.argumentExpression
      }
      if (!row) return
      const comparison = threshold(node)
      if (row.sites.length < 12) row.sites.push({ ...position(token), kind: 'read', comparison })
      else warning(token, '读取位置较多，仅列前 12 处。')
    })
    return { parameters: [...params.values()], constants: [...constants.values()].filter(item => item.sites.length > 1),
      warnings: [...warnings] }
  }
  for (const file of scripts) walk(file,index)
  if (forecast) {
    const rows = require('./tuning_forecast.cjs')(ts, forecast, {
      checker, scripts, walk, symbol, member, position, effects, declared, origin, warning, comparisons, builtin,
    })
    return { rows, warnings: [...warnings] }
  }
  if (world) {
    const probes = []
    const sites = require('./world_bindings.cjs')(ts, world, {
      checker, scripts, position, warning, inspect, symbol, member, builtin, unwrap, walk, parameter, reads, effects, probes,
    })
    return {sites, probes, warnings:[...warnings]}
  }
  return {reads:reads.map(node => ({...position(node.propertyName ?? node.name ?? node.argumentExpression), ...effects(node),
    comparison:threshold(node)})), warnings:[...warnings]}
}
