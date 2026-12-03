import type { Stmt } from "./ast.ts";
import type { Ir } from "./ir.ts";

// ---------- 从 IR 推断角色 ----------

export type Roles = { players: Set<string>; goals: Set<string>; hazards: Set<string> };
type AstNode = { kind?: string; [key: string]: unknown };

function visit(root: unknown, fn: (node: AstNode) => void, seen = new WeakSet<object>()): void {
  if (!root || typeof root !== "object" || seen.has(root)) return;
  seen.add(root);
  if (Array.isArray(root)) { for (const item of root) visit(item, fn, seen); return; }
  fn(root as AstNode);
  for (const [key, value] of Object.entries(root)) if (key !== "pos") visit(value, fn, seen);
}

const identName = (node: unknown): string | undefined =>
  node && typeof node === "object" && (node as AstNode).kind === "ident" ? String((node as AstNode).name) : undefined;
const calleeName = (node: AstNode): string | undefined => node.kind === "call" ? identName(node.callee) : undefined;

export function callsAny(body: unknown, names: string[]): boolean {
  let found = false;
  visit(body, n => { const c = calleeName(n); if (c && names.includes(c)) found = true; });
  return found;
}

/** 闭包：直接满足 direct，或调用了已满足的用户函数。 */
export function closure(ir: Ir, direct: (body: unknown) => boolean): (body: unknown) => boolean {
  const bodies = new Map<string, unknown>();
  for (const f of ir.fns) if (!f.extern && f.decl.kind === "fn") bodies.set(f.name, f.decl.body);
  const hit = new Set<string>();
  const test = (body: unknown) => direct(body) || callsAny(body, [...hit]);
  for (let changed = true; changed;) {
    changed = false;
    for (const [name, body] of bodies) if (!hit.has(name) && test(body)) { hit.add(name); changed = true; }
  }
  return test;
}

export function endsWith(result: "win" | "lose") {
  return (body: unknown) => {
    let found = false;
    visit(body, n => { if (calleeName(n) === "end" && identName((n.args as unknown[])[0]) === result) found = true; });
    return found;
  };
}

export function inferRoles(ir: Ir): Roles {
  const usesInput = closure(ir, body => {
    let found = false;
    visit(body, n => { if (n.kind === "member" && identName(n.obj) === "input") found = true; });
    return found;
  });
  const endsLose = closure(ir, endsWith("lose"));
  const players = new Set(ir.entityTypes.filter(e => e.handlers.some(h => h.event.kind === "input" || usesInput(h.body))).map(e => e.name));
  // 判负条件读到的状态：在碰撞里减少它（lives -= 1 或 lives = lives - 1）视为受伤
  const stateNames = new Set(ir.states.map(s => s.name));
  const loseStates = new Set<string>();
  for (const w of ir.whens) {
    if (endsLose(w.body)) visit(w.cond, n => { const name = identName(n); if (name && stateNames.has(name)) loseStates.add(name); });
  }
  const decreases = (n: AstNode, target: string) => n.op === "-=" || (n.op === "=" && (n.value as AstNode)?.kind === "binary"
    && (n.value as AstNode).op === "-" && identName((n.value as AstNode).left) === target);
  const hurts = closure(ir, body => {
    let found = endsLose(body);
    visit(body, n => {
      const target = n.kind === "assign" ? identName(n.target) : undefined;
      if (target && loseStates.has(target) && decreases(n, target)) found = true;
    });
    return found;
  });
  const hazardous = (body: Stmt[], playerRefs: Set<string>) => {
    let found = hurts(body);
    visit(body, n => { if (calleeName(n) === "destroy" && playerRefs.has(identName((n.args as unknown[])[0]) ?? "")) found = true; });
    return found;
  };
  const goals = new Set<string>(), hazards = new Set<string>();
  for (const e of ir.entityTypes) {
    for (const h of e.handlers) {
      if (h.event.kind !== "collide" && h.event.kind !== "trigger") continue;
      const other = h.event.type?.name;
      if (!other || other === "entity") continue;
      if (players.has(e.name) && !players.has(other)) {
        (hazardous(h.body, new Set(["self"])) ? hazards : goals).add(other);
      } else if (!players.has(e.name) && players.has(other)) {
        (hazardous(h.body, new Set([h.event.param])) ? hazards : goals).add(e.name);
      }
    }
  }
  for (const h of hazards) goals.delete(h);
  return { players, goals, hazards };
}
