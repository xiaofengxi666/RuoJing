// Closed numeric intervals. This analysis follows declarations in the virtual TS program only.
module.exports = function forecast(ts, inputs, api) {
  const { checker, scripts, walk, symbol, member, position, effects, declared, origin, warning, comparisons, builtin } = api
  const memo = new Map(), changed = new Set(Object.keys(inputs.proposed))
  const rows = [], overwritten = new Set()
  const unknown = () => ({ ids: [], hops: [], before: null, after: null })
  const variable = name => Object.hasOwn(inputs.current, name)
  const site = node => ({ ...position(node), text: node.getText().slice(0, 160) })
  const unique = values => [...new Set(values)]
  function combine(a, b) {
    return { ...unknown(), ids: unique([...a.ids, ...b.ids]), hops: unique([...a.hops, ...b.hops]).slice(0, 16) }
  }
  function read(name, node) {
    const value = inputs.current[name]
    const result = { ...unknown(), ids: [name], hops: [node] }
    if (overwritten.has(name)) return result
    const proposed = Object.hasOwn(inputs.proposed, name) ? inputs.proposed[name] : [value, value]
    return { ...result, before: [value, value], after: proposed }
  }
  function arithmetic(op, a, b) {
    if (!a || !b) return null
    let bounds
    switch (op) {
      case '+': bounds = [a[0] + b[0], a[1] + b[1]]; break
      case '-': bounds = [a[0] - b[1], a[1] - b[0]]; break
      case '*': bounds = a.flatMap(x => b.map(y => x * y)); break
      case '/':
        if (b[0] <= 0 && b[1] >= 0) return null
        bounds = a.flatMap(x => b.map(y => x / y)); break
      default: return null
    }
    return bounds.every(Number.isFinite) ? [Math.min(...bounds), Math.max(...bounds)] : null
  }
  function compute(op, a, b) {
    return { ...combine(a, b), before: arithmetic(op, a.before, b.before), after: arithmetic(op, a.after, b.after) }
  }
  function evaluate(n, depth = 0) {
    if (!n || depth > 24) return unknown()
    if (memo.has(n)) return memo.get(n)
    memo.set(n, unknown())
    const child = node => evaluate(node, depth + 1)
    let result = unknown()
    if (ts.isNumericLiteral(n) && Number.isFinite(Number(n.text))) {
      const point = [Number(n.text), Number(n.text)]
      result = { ...result, before: point, after: point }
    } else if (ts.isParenthesizedExpression(n) || ts.isAsExpression(n) || ts.isNonNullExpression(n)) {
      result = child(n.expression)
    } else if (ts.isIdentifier(n)) {
      let s = symbol(n)
      if (s?.flags & ts.SymbolFlags.Alias) s = checker.getAliasedSymbol(s)
      const decl = s?.valueDeclaration
      if (decl && ts.isVariableDeclaration(decl)) {
        result = child(decl.initializer)
        if (!(decl.parent.flags & ts.NodeFlags.Const)) result = { ...result, before: null, after: null }
        result = { ...result, hops: [...result.hops, decl.name] }
      } else if (decl && ts.isBindingElement(decl) && !decl.dotDotDotToken &&
                 ts.isObjectBindingPattern(decl.parent) && declared(decl.parent.parent) === 'values') {
        const name = (decl.propertyName ?? decl.name).text
        if (variable(name)) {
          result = read(name, decl)
          if (!(decl.parent.parent.parent.flags & ts.NodeFlags.Const)) result = { ...result, before: null, after: null }
        }
      }
    } else if (ts.isPropertyAccessExpression(n) || ts.isElementAccessExpression(n)) {
      const name = member(n)
      if (origin(n.expression) === 'values') {
        if (variable(name)) result = read(name, n)
        else if (!name) result = { ...result, ids: [...changed], hops: [n] }
      } else {
        result = combine(child(n.expression), n.argumentExpression ? child(n.argumentExpression) : unknown())
      }
    } else if (ts.isPrefixUnaryExpression(n) && [ts.SyntaxKind.MinusToken, ts.SyntaxKind.PlusToken].includes(n.operator)) {
      const neg = n.operator === ts.SyntaxKind.MinusToken
      result = compute(neg ? '-' : '+', { ...unknown(), before: [0,0], after: [0,0] }, child(n.operand))
    } else if (ts.isBinaryExpression(n)) {
      result = compute(n.operatorToken.getText(), child(n.left), child(n.right))
    } else if (!ts.isFunctionLike(n)) {
      // Retain the dependency even when a call or a runtime value prevents numerical evaluation.
      ts.forEachChild(n, c => { if (ts.isExpression(c)) result = combine(result, child(c)) })
    }
    if (result.hops.length > 16) result = { ...result, hops: result.hops.slice(0, 16), before: null, after: null }
    memo.set(n, result)
    return result
  }
  function test(op, a, b) {
    if (!a || !b) return null
    if (['==', '===', '!=', '!=='].includes(op)) {
      if (a[1] < b[0] || b[1] < a[0]) return op.startsWith('!')
      if (a[0] !== a[1] || b[0] !== b[1]) return null
    }
    const outcomes = unique(a.flatMap(x => b.map(y => comparisons[op](x, y))))
    return outcomes.length === 1 ? outcomes[0] : null
  }
  // The standard preview setter represents the proposed substitution, not a gameplay write.
  // Only accept a direct transfer from both named arguments. Other computed writes are ambiguous.
  function previewSetter(n, target) {
    if (!ts.isElementAccessExpression(target) || !ts.isBinaryExpression(n) ||
        n.operatorToken.kind !== ts.SyntaxKind.EqualsToken) return false
    let fn = n.parent
    while (fn && !ts.isFunctionLike(fn)) fn = fn.parent
    if (!fn || fn.parameters.length !== 2 || !ts.isBinaryExpression(fn.parent) || fn.parent.right !== fn ||
        member(fn.parent.left) !== '__ruojingSetTuning' ||
        !['window', 'globalThis'].some(name => builtin(fn.parent.left.expression, name))) return false
    const [key, value] = fn.parameters
    return ts.isIdentifier(key.name) && ts.isIdentifier(value.name) && ts.isIdentifier(target.argumentExpression) &&
      ts.isIdentifier(n.right) && symbol(target.argumentExpression) === symbol(key.name) && symbol(n.right) === symbol(value.name)
  }
  for (const file of scripts) walk(file, n => {
    const target = ts.isDeleteExpression(n) ? n.expression
      : ts.isBinaryExpression(n) && ts.isAssignmentOperator(n.operatorToken.kind) ? n.left
      : (ts.isPostfixUnaryExpression(n) || ts.isPrefixUnaryExpression(n)) &&
        [ts.SyntaxKind.PlusPlusToken, ts.SyntaxKind.MinusMinusToken].includes(n.operator) ? n.operand : null
    if (!target || !(ts.isPropertyAccessExpression(target) || ts.isElementAccessExpression(target)) ||
        origin(target.expression) !== 'values' || previewSetter(n, target)) return
    const name = member(target)
    if (name) overwritten.add(name)
    else for (const key of Object.keys(inputs.current)) overwritten.add(key)
    warning(target, '参数在运行中被改写，相关比较归为未知。')
  })
  for (const file of scripts) walk(file, n => {
    if (!ts.isBinaryExpression(n)) return
    const op = n.operatorToken.getText()
    const comparison = Object.hasOwn(comparisons, op)
    if (!comparison && !ts.isAssignmentOperator(n.operatorToken.kind)) return
    const rhs = evaluate(n.right)
    const lhs = comparison ? evaluate(n.left) : unknown()
    const trace = combine(lhs, rhs)
    if (!trace.ids.some(name => changed.has(name))) return
    if (rows.length >= 80) return warning(n, '推演结果超过 80 项，未列出其余表达式。')
    const effect = effects(comparison ? n : n.right)
    if (!comparison && !effect.fields.length && !effect.rules.length) return
    const before = comparison ? test(op, lhs.before, rhs.before) : null
    const after = comparison ? test(op, lhs.after, rhs.after) : null
    let status = 'unknown'
    if (before !== null && lhs.after && rhs.after) {
      status = after === null ? 'possible' : before === after ? 'unchanged' : 'changed'
    }
    rows.push({ ...site(n), ...effect, comparison, parameters: trace.ids, hops: trace.hops.map(site),
      status, before, after, before_range: !comparison && op === '=' ? rhs.before : null,
      after_range: !comparison && op === '=' ? rhs.after : null })
  })
  return rows
}
