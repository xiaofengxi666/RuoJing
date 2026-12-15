// Compare syntax trees only. Do not load or run the proposed game script.
const { readFileSync } = require('node:fs')
const { createRequire } = require('node:module')
const { parse } = createRequire(process.argv[2])('@babel/parser')
const { before, after } = JSON.parse(readFileSync(0, 'utf8'))

const methods = new Set(('save restore translate rotate scale setTransform resetTransform beginPath closePath moveTo lineTo ' +
  'arc arcTo ellipse rect roundRect quadraticCurveTo bezierCurveTo fill stroke clip fillRect strokeRect clearRect ' +
  'drawImage fillText strokeText setLineDash').split(' '))
const styles = new Set(('fillStyle strokeStyle lineWidth lineCap lineJoin miterLimit lineDashOffset shadowColor shadowBlur ' +
  'shadowOffsetX shadowOffsetY globalAlpha globalCompositeOperation font textAlign textBaseline imageSmoothingEnabled').split(' '))
const math = new Set('abs ceil cos floor hypot max min pow round sin sqrt tan'.split(' '))
const property = node => node?.type === 'MemberExpression' && !node.computed &&
  node.object.type === 'Identifier' && node.property.type === 'Identifier' && node.property.name

function value(node) {
  switch (node.type) {
    case 'NumericLiteral': case 'StringLiteral': case 'BooleanLiteral': case 'Identifier': return true
    case 'ArrayExpression': return node.elements.every(e => e && value(e))
    case 'MemberExpression': return !node.computed && value(node.object) && node.property.type === 'Identifier'
    case 'UnaryExpression': return ['+','-','!'].includes(node.operator) && value(node.argument)
    case 'BinaryExpression': return value(node.left) && value(node.right)
    case 'ConditionalExpression': return value(node.test) && value(node.consequent) && value(node.alternate)
    case 'TemplateLiteral': return node.expressions.every(value)
    case 'CallExpression': return math.has(property(node.callee)) && node.callee.object.name === 'Math' && node.arguments.every(value)
    default: return false
  }
}

// Each contiguous drawing block must stay in the same function, branch and order
// relative to every non-drawing statement, and use the same canvas receiver.
function receiver(statement) {
  if (statement.type !== 'ExpressionStatement') return
  const expr = statement.expression
  if (expr.type === 'CallExpression' && methods.has(property(expr.callee)) && expr.arguments.every(value)) {
    return expr.callee.object.name
  }
  if (expr.type === 'AssignmentExpression' && expr.operator === '=' && styles.has(property(expr.left)) && value(expr.right)) {
    return expr.left.object.name
  }
}

function skeleton(source) {
  const ast = parse(source, {sourceType:'unambiguous', attachComment:false})
  function visit(node, painting, parent) {
    if (!node || typeof node !== 'object') return
    if (['FunctionDeclaration','FunctionExpression','ArrowFunctionExpression','ObjectMethod','ClassMethod'].includes(node.type)) {
      const name = node.id?.name ?? node.key?.name ?? parent?.id?.name ?? parent?.key?.name ?? ''
      painting = /^(draw|paint|render|illustrate|shade|sketch|scene|background|foreground)/i.test(name)
    }
    if (painting && node.type === 'BlockStatement') {
      const body = []
      for (const statement of node.body) {
        const target = receiver(statement)
        if (target && /^(ctx\d*|context|canvasCtx|c|g|pen|brush|gx|gfx|bgCtx|fgCtx)$/i.test(target)) {
          if (body.at(-1)?.paint !== target) body.push({paint:target})
        } else body.push(statement)
      }
      node.body = body
    }
    for (const [key, child] of Object.entries(node)) {
      if (['start','end','loc','extra','comments'].includes(key)) delete node[key]
      else if (Array.isArray(child)) child.forEach(item => visit(item, painting, node))
      else visit(child, painting, node)
    }
  }
  visit(ast, false)
  return JSON.stringify(ast)
}
try {
  process.stdout.write(skeleton(before) === skeleton(after) ? 'match' : 'changed')
} catch {
  process.stdout.write('unverified')
}
