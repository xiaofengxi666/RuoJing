// 语言关键字单表：解析器与编辑器（Monarch 高亮/补全）共用，避免两边漂移。

export const TOP_LEVEL = new Set([
  "game", "material", "state", "entity", "prefab", "spawn", "camera", "light", "sky",
  "ui", "when", "fn", "extern", "audio", "enum", "repeat",
]);
export const ENTITY_ITEMS = new Set([
  "mesh", "collider", "rigidbody", "prop", "at", "rotate", "scale", "tag", "audio", "on", "child", "anim",
]);
export const STMT_KEYWORDS = new Set(["let", "if", "for", "return", "break", "continue", "else", "in"]);
export const ANCHORS = new Set([
  "topLeft", "top", "topRight", "left", "center", "right", "bottomLeft", "bottom", "bottomRight",
]);
export const FLAGS = new Set(["trigger", "loop", "shadow", "kinematic", "freezeRotation", "receiveShadow", "castShadow"]);
// anim 的播放方式旗标与关键帧轨道
export const ANIM_FLAGS = new Set(["loop", "pingpong", "auto", "ease"]);
export const ANIM_TRACKS = new Set(["position", "rotation", "scale", "color"]);
export const TYPE_NAMES = new Set([
  "int", "float", "bool", "string", "vec2", "vec3", "color", "entity", "result", "bounds", "void",
]);
// 处理器内可读的伪变量
export const BUILTINS = new Set(["self", "other", "dt", "time", "grounded", "win", "lose", "input", "true", "false", "parent", "offset", "attached"]);

export const KEYWORDS: string[] = [
  ...TOP_LEVEL, ...ENTITY_ITEMS, ...STMT_KEYWORDS, ...FLAGS, ...TYPE_NAMES, ...BUILTINS,
  ...ANIM_FLAGS, ...ANIM_TRACKS, "key", "2d", "3d", "none",
];
