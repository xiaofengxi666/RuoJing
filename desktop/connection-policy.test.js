const { test } = require('node:test')
const assert = require('node:assert/strict')
const { isAppUrl, trustedSender, localUrl } = require('./connection-policy')

test('only the exact application documents may acquire the preload credential', () => {
  const sources = ['http://127.0.0.1:8765', 'http://localhost:5173']
  for (const url of ['http://127.0.0.1:8765/', 'http://localhost:5173/index.html']) assert.ok(isAppUrl(url, sources))
  for (const url of ['http://127.0.0.1:8765/play/p/index.html', 'http://127.0.0.1:8765/files/p/game.html',
    'http://127.0.0.1:8766/', 'https://foreign.example/', 'http://user@127.0.0.1:8765/', 'data:text/html,test']) assert.equal(isAppUrl(url, sources), false)
  const frame = { url: sources[0] + '/' }
  const window = { webContents: { mainFrame: frame } }
  assert.ok(trustedSender({ sender: window.webContents, senderFrame: frame }, window, sources))
  assert.equal(trustedSender({ sender: window.webContents, senderFrame: { ...frame } }, window, sources), false)
  assert.equal(trustedSender({ sender: {}, senderFrame: frame }, window, sources), false)
  frame.url = sources[0] + '/play/p/index.html'
  assert.equal(trustedSender({ sender: window.webContents, senderFrame: frame }, window, sources), false)
})

test('startup cannot deliver a credential to a remote or ambiguous URL', () => {
  assert.equal(localUrl('http://localhost:5173/'), 'http://localhost:5173')
  for (const url of ['https://remote.example', 'file:///test', 'http://user:pass@127.0.0.1',
    'http://127.0.0.1/play/p', 'http://localhost?token=x', 'http://127.0.0.1.evil.example']) assert.throws(() => localUrl(url))
})
