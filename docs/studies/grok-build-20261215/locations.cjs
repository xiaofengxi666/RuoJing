// Score all three retrieval methods by the same unit, the enclosing function.
// No project code or tsconfig is loaded. Input is a map of JS texts and positions.
const fs = require('node:fs')
const ts = require(process.argv[2])
const { files, target, byName, byPosition } = JSON.parse(fs.readFileSync(0, 'utf8'))
const scripts = new Map(Object.entries(files).map(([name, text]) =>
  [name, ts.createSourceFile(name, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.JS)]))

function owner({ path, line, column }) {
  const script = scripts.get(path)
  if (!script) return null
  const offset = script.getPositionOfLineAndCharacter(line - 1, column - 1)
  let token = ts.getTokenAtPosition(script, offset)
  while (token && !ts.isFunctionLike(token)) token = token.parent
  if (!token) return null
  const start = script.getLineAndCharacterOfPosition(token.getStart(script)).line + 1
  return path + ':' + start
}

function top(hits) {
  return hits ? [...new Set(hits.map(owner).filter(Boolean))].slice(0, 3) : null
}

const expected = owner(target)
if (!expected) throw Error('The edited token must belong to a function')
process.stdout.write(JSON.stringify({ expected, name: top(byName), position: top(byPosition), ts: ts.version }))
