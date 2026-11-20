/// <reference types="vite/client" />

declare module 'monaco-editor/basic-languages/monaco.contribution';
declare module 'monaco-editor/editor/editor.worker?worker' {
  const worker: new () => Worker
  export default worker
}
