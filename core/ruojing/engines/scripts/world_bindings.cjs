// Use the same virtual TypeScript program and original HTML coordinates as tuning impact.
// Emit only evidence positions and names. No imports or expressions from a game are run.
module.exports = function worldBindings(ts, query, api) {
  const { checker, scripts, position, warning, inspect, symbol, member, builtin, unwrap, walk, parameter, reads, effects } = api
  const sites = [], seen = new Set()
  function owner(node) {
    for (let fn = node; fn; fn = fn.parent) {
      if (!ts.isFunctionLike(fn)) continue
      if (fn.name) return fn.name.text
      if (ts.isVariableDeclaration(fn.parent) || ts.isPropertyAssignment(fn.parent)) return fn.parent.name.text
      return null
    }
  }
  function add(kind, token, { name = owner(token), fields = [], rules = [], event = null } = {}) {
    const where = position(token)
    const id = JSON.stringify([kind, where, event])
    if (seen.has(id)) return
    seen.add(id)
    if (sites.length >= 32) return warning(token, '关联位置超过 32 处，仅显示部分结果。')
    sites.push({ kind, ...where, symbol: name?.slice(0, 128) || null, event, fields, rules })
  }
  if (parameter) {
    // Keep parent pointers to the config file even when its JSON is minified.
    const doc = ts.createSourceFile('/game/tuning.json', query.config, ts.ScriptTarget.Latest, true, ts.ScriptKind.JSON)
    const prop = (obj, name) => obj && ts.isObjectLiteralExpression(obj)
      ? obj.properties.find(p => p.name?.text === name)?.initializer : undefined
    const params = prop(doc.statements[0]?.expression, 'parameters')
    if (params && ts.isArrayLiteralExpression(params)) {
      for (const item of params.elements) {
        const value = prop(item, 'value')
        if (value && prop(item, 'id')?.text === parameter) add('config', value, { name: parameter })
      }
    }
    for (const read of reads)
      add('read', read.propertyName ?? read.name ?? read.argumentExpression, effects(read))
    return sites
  }

  function keyOf(node) {
    const key = symbol(node)
    return key?.flags & ts.SymbolFlags.Alias ? checker.getAliasedSymbol(key) : key
  }
  function declaration(node) {
    node = unwrap(node)
    if (!node || !ts.isIdentifier(node)) return node
    const decl = keyOf(node)?.valueDeclaration
    return decl && ts.isVariableDeclaration(decl) ? unwrap(decl.initializer) : decl
  }
  // Bind the receiver by lexical identity. hero.hp and enemy.hp are unrelated
  // even when they share a property declaration or appear in adjacent statements.
  function reference(node) {
    let expr = unwrap(node)
    const path = []
    while (expr && (ts.isPropertyAccessExpression(expr) || ts.isElementAccessExpression(expr))) {
      const part = member(expr) ?? (expr.argumentExpression && ts.isNumericLiteral(expr.argumentExpression)
        ? expr.argumentExpression.text : null)
      if (!part || part.includes('.')) return
      path.unshift(part)
      expr = unwrap(expr.expression)
    }
    if (!expr || !ts.isIdentifier(expr)) return
    const key = keyOf(expr)
    if (key?.declarations?.length) return { key, path }
  }
  if (query.field) {
    const exposures = new Map()
    function expose(node, path) {
      if (ts.isObjectLiteralExpression(node)) {
        for (const p of node.properties) {
          if (!p.name?.text || p.name.text.includes('.')) continue
          const name = [path, p.name.text].filter(Boolean).join('.')
          if (ts.isPropertyAssignment(p)) expose(unwrap(p.initializer), name)
          if (ts.isShorthandPropertyAssignment(p)) expose(p.name, name)
        }
        return
      }
      const ref = reference(node)
      if (ref) {
        if (!exposures.has(ref.key)) exposures.set(ref.key, [])
        exposures.get(ref.key).push({ prefix: ref.path, path })
      }
      if (query.field === path || (ref && (!path || query.field.startsWith(path + '.'))))
        add('expose', node)
    }
    for (const [node, path] of inspect) expose(node, path)
    function pathsFor(ref) {
      if (!ref) return []
      return (exposures.get(ref.key) ?? []).flatMap(({ prefix, path }) => {
        if (!prefix.every((part, i) => ref.path[i] === part)) return []
        const field = [path, ...ref.path.slice(prefix.length)].filter(Boolean).join('.')
        return field && field.length <= 120 ? [field] : []
      })
    }
    function exposedPaths(node) { return pathsFor(reference(node)) }

    // Only follow a return-value update of the same inspected state, e.g.
    // book = step(book, 'purchase'). Both functions must resolve to the same
    // project's rules module. A name like "step" alone is not a binding.
    function ruleCall(call, name) {
      if (!call || !ts.isCallExpression(call) || !ts.isIdentifier(call.expression)) return
      const imports = symbol(call.expression)?.declarations
      if (imports?.length !== 1 || !ts.isImportSpecifier(imports[0])) return
      const fn = keyOf(call.expression)?.valueDeclaration
      if (fn && ts.isFunctionDeclaration(fn) && fn.name?.text === name &&
          fn.getSourceFile() !== call.getSourceFile() && position(fn).path === 'src/rules.js') return fn
    }
    function ruleUpdate(write) {
      if (!ts.isBinaryExpression(write) || write.operatorToken.kind !== ts.SyntaxKind.EqualsToken ||
          !ts.isIdentifier(write.left)) return
      const key = keyOf(write.left), decl = key?.valueDeclaration, call = unwrap(write.right)
      if (!decl || !ts.isVariableDeclaration(decl) || !decl.initializer ||
          !exposures.get(key)?.some(e => e.path === query.field && e.prefix.length)) return
      const fn = ruleCall(call, 'step')
      if (fn && ruleCall(unwrap(decl.initializer), 'createState')?.getSourceFile() === fn.getSourceFile() &&
          call.arguments.length === 2 && keyOf(call.arguments[0]) === key)
        return { root: key, fn, action: call.arguments[1] }
    }
    function operandRef(node, root) {
      const ref = reference(node)
      if (!root || !ref || ref.key === root) return ref
      // Allow one block-local const alias of the returned state. Check the
      // actual operands again at the comparison in the disposable page.
      const decl = ref.key.valueDeclaration
      if (!decl || !ts.isVariableDeclaration(decl) || !(decl.parent.flags & ts.NodeFlags.Const) ||
          !decl.initializer || !ts.isVariableStatement(decl.parent.parent)) return ref
      const block = decl.parent.parent.parent
      let scope = node.parent
      while (scope && scope !== block && !ts.isFunctionLike(scope)) scope = scope.parent
      if (scope !== block || decl.end > node.getStart()) return ref
      const base = reference(decl.initializer)
      if (base?.key !== root || base.path.length !== 1) return ref
      return { key: root, path: [...base.path, ...ref.path] }
    }
    // Pair an entry guard with a matching early return in step(state, 'action').
    // Resolve each side against its own scope. Do not assume the page actually
    // calls step on a rejected action; count that separately in the browser.
    function moduleGuard(update, op, left, right) {
      const { fn, action } = update
      if (!ts.isStringLiteral(action) || !/^[\w-]{1,64}$/.test(action.text) ||
          fn.parameters.length !== 2 || !fn.body || !fn.parameters.every(p => ts.isIdentifier(p.name))) return
      const [stateKey, actionKey] = fn.parameters.map(p => keyOf(p.name))
      const matches = []
      function samePath(expr, expected) {
        const ref = operandRef(expr, stateKey)
        return ref?.key === stateKey && ref.path.length === expected.length &&
          ref.path.every((name, index) => name === expected[index])
      }
      function compare(expr) {
        expr = unwrap(expr)
        if (!ts.isBinaryExpression(expr)) return
        if (expr.operatorToken.kind === ts.SyntaxKind.BarBarToken) {
          compare(expr.left)
          compare(expr.right)
        } else if (expr.operatorToken.getText() === op &&
            samePath(expr.left, left) && samePath(expr.right, right)) {
          matches.push({ ...position(expr), action: action.text, operator: position(expr.operatorToken),
            width: expr.getWidth() })
        }
      }
      for (const branch of fn.body.statements) {
        if (!ts.isIfStatement(branch) || !ts.isBlock(branch.thenStatement)) continue
        const test = unwrap(branch.expression)
        if (!ts.isBinaryExpression(test) || test.operatorToken.kind !== ts.SyntaxKind.EqualsEqualsEqualsToken ||
            keyOf(test.left) !== actionKey || !ts.isStringLiteral(test.right) || test.right.text !== action.text) continue
        for (const guard of branch.thenStatement.statements) {
          if (ts.isIfStatement(guard) && !guard.elseStatement && ts.isReturnStatement(guard.thenStatement) &&
              keyOf(guard.thenStatement.expression) === stateKey) compare(guard.expression)
        }
      }
      if (matches.length === 1) return matches[0]
    }
    // A diagnostic replay needs a real, assignable binding, not just a matching
    // spelling in an inspect result. Emit locations only, never executable text.
    const comparisons = new Map()
    function boundary(expr, update) {
      const root = update?.root
      const op = expr.operatorToken.getText()
      if (!['<', '<=', '>', '>=', '===', '!==', '==', '!='].includes(op)) return
      const previous = comparisons.get(expr)
      if (previous) {
        // A shared guard need not lead to the first action encountered by the walker.
        if (previous.action !== update?.action) delete previous.probe.rule
        return
      }
      let operand = unwrap(expr.left), literal = unwrap(expr.right), reversed = false
      if (!reference(operand)) {
        [operand, literal] = [literal, operand]
        reversed = true
      }
      const negative = ts.isPrefixUnaryExpression(literal) && literal.operator === ts.SyntaxKind.MinusToken
      if (negative) literal = literal.operand
      const ref = operandRef(operand, root), fields = pathsFor(ref)
      if (!ref || fields.length !== 1 || fields[0] === query.field || ref.key.declarations.length !== 1) return
      let threshold
      if (ts.isNumericLiteral(literal)) {
        const limit = Number(literal.text) * (negative ? -1 : 1)
        if (!Number.isFinite(limit) || Math.abs(limit) >= Number.MAX_SAFE_INTEGER) return
        threshold = { limit }
      } else {
        if (negative || reversed) return
        const other = operandRef(literal, root)
        const limits = pathsFor(other)
        if (limits.length !== 1 || limits[0] === fields[0] || limits[0] === query.field ||
            other.key.declarations.length !== 1 || other.key.valueDeclaration?.getSourceFile() !== expr.getSourceFile()) return
        threshold = { limitField: limits[0], operator: position(expr.operatorToken) }
        if (root && ref.key === root && other.key === root)
          threshold.rule = moduleGuard(update, op, ref.path, other.path)
      }
      const decl = ref.key.valueDeclaration
      if (!decl || !ts.isVariableDeclaration(decl) || !ts.isIdentifier(decl.name) ||
          decl.getSourceFile() !== expr.getSourceFile() || !ts.isVariableStatement(decl.parent.parent)) return
      const statement = decl.parent.parent
      if (!ts.isSourceFile(statement.parent) && !ts.isBlock(statement.parent)) return
      const names = [decl.name.text, ...ref.path]
      if (names.some(name => !/^[a-zA-Z_$][a-zA-Z0-9_$]*$/.test(name) ||
          ['__proto__', 'prototype', 'constructor', 'globalThis'].includes(name))) return
      // Support a single data property on an ordinary object literal. Skip
      // accessors, computed keys, spreads, arrays and rebinding the object.
      if (root && ref.key === root) {
        if (!threshold.limitField || ref.path.length < 1 || ref.path.length > 2) return
        threshold.module = 'src/rules.js'
      } else if (ref.path.length) {
        const obj = unwrap(decl.initializer)
        if (ref.path.length !== 1 || !(decl.parent.flags & ts.NodeFlags.Const) || !obj ||
            !ts.isObjectLiteralExpression(obj) || !obj.properties.every(p =>
              (ts.isPropertyAssignment(p) || ts.isShorthandPropertyAssignment(p)) && !ts.isComputedPropertyName(p.name)) ||
            !obj.properties.some(p => p.name.text === ref.path[0])) return
      } else if (decl.parent.flags & ts.NodeFlags.Const) return
      const where = position(expr)
      if (!/\.(?:m?js|html?)$/i.test(where.path)) return
      if (api.probes.length >= 24) return warning(expr, '数值条件超过 24 处，暂不生成自动对照。')
      const probe = { ...where, field: fields[0], op, ...threshold, reversed, names, width: expr.getWidth(),
        declaration: { ...position(statement), width: statement.getWidth() } }
      comparisons.set(expr, { probe, action: update?.action })
      api.probes.push(probe)
    }
    function inputs(write, update) {
      const fields = new Set(), expanded = new Set()
      const collect = expr => {
        if (ts.isFunctionLike(expr)) return
        if (ts.isBinaryExpression(expr)) boundary(expr, update)
        if (ts.isIdentifier(expr) || ts.isPropertyAccessExpression(expr) || ts.isElementAccessExpression(expr)) {
          const paths = pathsFor(operandRef(expr, update?.root))
          for (const path of paths) if (path !== query.field) fields.add(path)
          // Expand only immutable temporaries. Avoid following mutable assignments,
          // function calls or shadowed declarations as if they were the same state.
          if (!paths.length && ts.isIdentifier(expr)) {
            const decl = keyOf(expr)?.valueDeclaration
            if (decl && ts.isVariableDeclaration(decl) && decl.initializer && decl.parent.flags & ts.NodeFlags.Const &&
                !expanded.has(decl) && expanded.size < 24 && decl.getSourceFile() === write.getSourceFile()) {
              expanded.add(decl)
              collect(decl.initializer)
            }
          }
          return
        }
        ts.forEachChild(expr, collect)
      }
      if (ts.isBinaryExpression(write)) collect(write.right)
      // Enclosing conditions and earlier direct return guards in this block only.
      for (let node = write; node.parent && !ts.isFunctionLike(node.parent); node = node.parent) {
        const parent = node.parent
        if (ts.isIfStatement(parent) || ts.isConditionalExpression(parent)) collect(parent.expression)
        if (!ts.isBlock(parent)) continue
        for (const item of parent.statements) {
          if (item === node) break
          if (!ts.isIfStatement(item) || item.elseStatement) continue
          const then = item.thenStatement
          if (ts.isReturnStatement(then) || ts.isBlock(then) && then.statements.some(ts.isReturnStatement))
            collect(item.expression)
        }
      }
      if (fields.size > 8) warning(write, '读取的状态字段超过 8 个，已省略部分条件。')
      return [...fields].sort().slice(0, 8)
    }
    for (const file of scripts) walk(file, node => {
      let target
      if (ts.isBinaryExpression(node) && ts.isAssignmentOperator(node.operatorToken.kind)) target = node.left
      if ((ts.isPrefixUnaryExpression(node) || ts.isPostfixUnaryExpression(node)) &&
          [ts.SyntaxKind.PlusPlusToken, ts.SyntaxKind.MinusMinusToken].includes(node.operator)) target = node.operand
      if (!target) return
      const update = ruleUpdate(node)
      if (update || exposedPaths(target).includes(query.field))
        add('write', target.name ?? target.argumentExpression ?? target, { fields: inputs(node, update) })
    })
    return sites
  }

  const normalized = text => text.replace(/=(?:'([a-zA-Z0-9_-]+)'|([a-zA-Z0-9_-]+))\]/g,
    (_, quoted, bare) => '="' + (quoted ?? bare) + '"]')
  function selector(node) {
    const call = declaration(node)
    if (!call || !ts.isCallExpression(call) || !call.arguments.length ||
        !ts.isStringLiteralLike(call.arguments[0]) || !call.expression.expression ||
        !builtin(call.expression.expression, 'document')) return
    const method = member(call.expression), text = call.arguments[0].text
    if (method === 'getElementById') return '#' + text
    if (method === 'querySelector') return normalized(text)
  }
  function listener(event, receiver, handler) {
    const fn = declaration(handler)
    if (!fn || !ts.isFunctionLike(fn) || !fn.body) return
    const name = fn.name?.text ?? (ts.isIdentifier(handler) ? handler.text : null)
    if (query.selector) {
      const compatible = query.action === 'touch' ? /^(touch(start|end|move)|pointer(down|up|move)|click)$/ :
        /^(click|contextmenu|pointer(down|up)|mouse(down|up))$/
      if (compatible.test(event) && selector(receiver) === normalized(query.selector))
        add('selector', fn.name ?? fn, { name, event })
      return
    }
    if (!query.code || !/^key(down|up|press)$/.test(event)) return
    const arg = fn.parameters[0]?.name
    const parameterKey = arg && ts.isIdentifier(arg) && keyOf(arg)
    let specific = false
    function match(expr, literal) {
      if (!parameterKey || !ts.isStringLiteralLike(literal) || !['code', 'key'].includes(member(expr)) ||
          keyOf(expr.expression) !== parameterKey) return
      specific = true
      const expected = member(expr) === 'code' ? query.code : query.code === 'Space' ? ' ' :
        query.code.replace(/^Key([A-Z])$/, (_, key) => key.toLowerCase()).replace(/^Digit(\d)$/, '$1')
      if (literal.text === expected) add('key', literal, { name, event })
    }
    function visit(node) {
      if (ts.isFunctionLike(node)) return
      if (ts.isBinaryExpression(node) && ['==', '===', '!=', '!=='].includes(node.operatorToken.getText())) {
        match(node.left, node.right)
        match(node.right, node.left)
      }
      if (ts.isSwitchStatement(node))
        for (const clause of node.caseBlock.clauses) if (ts.isCaseClause(clause)) match(node.expression, clause.expression)
      ts.forEachChild(node, visit)
    }
    visit(fn.body)
    if (!specific) add('listener', fn.name ?? fn, { name, event })
  }
  for (const file of scripts) walk(file, node => {
    if (ts.isCallExpression(node)) {
      if ((member(node.expression) === 'addEventListener' || builtin(node.expression, 'addEventListener')) &&
          node.arguments.length >= 2 && ts.isStringLiteralLike(node.arguments[0]))
        listener(node.arguments[0].text, node.expression.expression, node.arguments[1])
      if (ts.isIdentifier(node.expression) && node.expression.text === 'listen' &&
          node.arguments.length >= 3 && ts.isStringLiteralLike(node.arguments[1]))
        listener(node.arguments[1].text, node.arguments[0], node.arguments[2])
    }
    if (ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.EqualsToken &&
        member(node.left)?.startsWith('on')) listener(member(node.left).slice(2), node.left.expression, node.right)
  })
  return sites
}
