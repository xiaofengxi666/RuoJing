// Decode declared data from the AST. Never load modules from the game project.
const { readFileSync } = require('node:fs')
const { posix } = require('node:path')
const { createRequire } = require('node:module')
const { parse } = createRequire(process.argv[2])('@babel/parser')
const { files, tables } = JSON.parse(readFileSync(0, 'utf8'))

const tableName = name => Object.hasOwn(tables, name.replaceAll('_', '').toLowerCase())
const propertyName = prop => prop.type === 'ObjectProperty' && !prop.computed
  ? (prop.key.name ?? prop.key.value) : undefined
const unwrap = node => {
  while (node && ['TSAsExpression', 'TSSatisfiesExpression', 'TSTypeAssertion'].includes(node.type)) {
    node = node.expression
  }
  if (node?.type === 'CallExpression' && node.callee.type === 'MemberExpression' &&
    !node.callee.computed && node.callee.object.name === 'Object' && node.callee.property.name === 'freeze' &&
    node.arguments.length === 1) return node.arguments[0]
  return node
}

function literal(node, text, anchors, path = [], depth = 0) {
  node = unwrap(node)
  if (!node || depth > 6) return undefined
  switch (node.type) {
    case 'StringLiteral':
      return node.value.slice(0, 1600)
    case 'NumericLiteral':
    case 'BooleanLiteral':
      return node.value
    case 'UnaryExpression':
      if (node.operator === '-' && node.argument.type === 'NumericLiteral') return -node.argument.value
      return undefined
    case 'ArrayExpression':
      return node.elements.slice(0, 120).map((element, index) => literal(element, text, anchors, [...path, String(index)], depth + 1))
    case 'ObjectExpression': {
      const result = Object.create(null)
      if (node.properties.some(prop => prop.type === 'SpreadElement' || prop.computed)) return undefined
      for (const prop of node.properties.slice(0, 120)) {
        const key = propertyName(prop)
        if (typeof key !== 'string' || key.length > 80 || Object.hasOwn(result, key)) return undefined
        const field = [...path, key]
        const value = literal(prop.value, text, anchors, field, depth + 1)
        result[key] = value
        const raw = text.slice(prop.value.start, prop.value.end)
        const anchor = text.slice(prop.start, prop.value.end)
        if (anchor.length <= 200 && /^(?:-?\d+(?:\.\d+)?|true|false)$/.test(raw)) {
          anchors.push([field, anchor])
        }
      }
      return result
    }
    default:
      return undefined
  }
}

function declarations(file, text) {
  const ext = posix.extname(file).toLowerCase()
  const plugins = []
  if (ext === '.ts' || ext === '.tsx') plugins.push('typescript')
  if (ext !== '.ts') plugins.push('jsx')
  const { program } = parse(text, { sourceType: 'unambiguous', plugins })
  const results = []
  const collect = (name, node) => {
    const anchors = []
    const value = literal(node, text, anchors)
    if (value && typeof value === 'object') results.push([name, value, anchors])
  }
  for (const statement of program.body) {
    if (statement.type === 'ExportDefaultDeclaration') {
      const stem = posix.basename(file, ext)
      const object = unwrap(statement.declaration)
      const members = object?.type === 'ObjectExpression'
        ? object.properties.filter(prop => typeof propertyName(prop) === 'string' && tableName(propertyName(prop))) : []
      if (members.length) {
        for (const prop of members) collect(propertyName(prop), prop.value)
      } else if (tableName(stem)) {
        collect(stem, object)
      }
      continue
    }
    const declaration = statement.type === 'ExportNamedDeclaration' ? statement.declaration : statement
    if (declaration?.type === 'VariableDeclaration') {
      for (const { id, init } of declaration.declarations) {
        if (id.type === 'Identifier' && tableName(id.name)) collect(id.name, init)
      }
    }
    if (declaration?.type === 'FunctionDeclaration' && ['fresh', 'createInitialState'].includes(declaration.id?.name)) {
      const returned = declaration.body.body.find(statement => statement.type === 'ReturnStatement')
      if (returned) collect('initialState', returned.argument)
    }
  }
  return results
}

const results = Object.create(null)
for (const [file, text] of files) {
  try {
    const extracted = declarations(file, text)
    if (extracted.length) results[file] = extracted
  } catch (error) {
    // One unfinished script should not hide the rest of the game's tables.
    if (!(error instanceof SyntaxError) && !(error instanceof RangeError)) throw error
  }
}
process.stdout.write(JSON.stringify(results))
