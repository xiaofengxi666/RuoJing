/// <reference types="vite/client" />

declare module 'monaco-editor/languages/definitions/typescript/register';
declare module 'monaco-editor/editor/editor.worker?worker' {
  const worker: new () => Worker
  export default worker
}
