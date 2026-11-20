import type { Handler } from "../ast.ts";
import type { Ir, IrEntity } from "../ir.ts";

function ident(name: string): string {
  return [...name].map(ch => /[A-Za-z0-9_]/.test(ch) ? ch : "_u" + ch.codePointAt(0)!.toString(16)).join("");
}

/** Name handlers by their event, so adding a different event does not rename existing code. */
export class ReadableNames {
  private readonly props = new Map<IrEntity, string>();
  private readonly handlers = new Map<Handler, string>();

  constructor(ir: Ir) {
    const used = new Set(ir.fns.flatMap(f => [`u_${f.name}`, `u_${ident(f.name)}`, `n_${ident(f.name)}`]));
    const allocate = (base: string): string => {
      let name = base;
      for (let n = 2; used.has(name); n++) name = `${base}_${n}`;
      used.add(name);
      return name;
    };
    for (const entity of ir.entityTypes) {
      this.props.set(entity, allocate(`${ident(entity.name)}_InitProperties`));
      for (const handler of entity.handlers) {
        const event = handler.event;
        let label: string;
        switch (event.kind) {
          case "start": label = "OnStart"; break;
          case "update": label = "OnUpdate"; break;
          case "collide": label = `OnCollide_${ident(event.type?.name ?? "entity")}`; break;
          case "trigger": label = `OnTrigger_${ident(event.type?.name ?? "entity")}`; break;
          case "input": label = `OnInput_${ident(event.input)}`; break;
          case "timer": label = "OnTimer"; break;
        }
        this.handlers.set(handler, allocate(`${ident(entity.name)}_${label}`));
      }
    }
  }

  propInit(entity: IrEntity): string { return this.props.get(entity)!; }
  handler(handler: Handler): string { return this.handlers.get(handler)!; }
}
