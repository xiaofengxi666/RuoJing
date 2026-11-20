import type { Expr } from "../ast.ts";
import { constBool, type IrEntity, type IrProp } from "../ir.ts";
import { cppNum, cppStr } from "./cpp.ts";

type Field = { type: string; initial: string; box: (value: string) => string };

function literalNumber(expr: Expr): number | undefined {
  const atom = expr.kind === "unary" && (expr.op === "-" || expr.op === "+") ? expr.arg : expr;
  if (atom.kind !== "num" || !Number.isFinite(atom.value)) return;
  return expr.kind === "unary" && expr.op === "-" ? -atom.value : atom.value;
}

function numberText(value: number): string { return Object.is(value, -0) ? "-0.0" : cppNum(value); }

function literalField(prop: IrProp): Field | undefined {
  const expr = prop.init;
  switch (prop.type) {
    case "int": case "float": {
      const value = literalNumber(expr);
      if (value === undefined) return;
      if (prop.type === "int") {
        if (!Number.isSafeInteger(value) || Object.is(value, -0)) return;
        return { type: "int64", initial: `${value}LL`, box: field => `RJNum(static_cast<double>(${field}))` };
      }
      return { type: "double", initial: numberText(value), box: field => `RJNum(${field})` };
    }
    case "bool": {
      const value = constBool(expr);
      if (value !== undefined) return { type: "bool", initial: String(value), box: field => `RJBool(${field})` };
      return;
    }
    case "string":
      if (expr.kind === "str" && !expr.value.includes("\0")) return { type: "FString", initial: cppStr(expr.value), box: field => `RJStr(${field})` };
      return;
    case "vec2": case "vec3": {
      const items = expr.kind === "vec" ? expr.items
        : expr.kind === "call" && expr.callee.kind === "ident" && expr.callee.name === prop.type ? expr.args : [];
      const coords: string[] = [];
      for (const item of items) {
        const value = literalNumber(item);
        if (value === undefined) return;
        coords.push(numberText(value));
      }
      const is3d = prop.type === "vec3";
      if (is3d && coords.length === 1) coords.push(coords[0]!, coords[0]!);
      if (coords.length !== (is3d ? 3 : 2)) return;
      const type = is3d ? "FVector" : "FVector2D";
      return { type, initial: `${type}(${coords.join(", ")})`, box: field => is3d
        ? `RJVec3(${field}.X, ${field}.Y, ${field}.Z)` : `RJVec2(${field}.X, ${field}.Y)` };
    }
  }
}

// UE config keys are case-insensitive; escaping with a reserved digit keeps them stable across reordering.
function keyPart(name: string, entity: boolean): string {
  return [...name].map((char, index) => (entity && index === 0 ? /[A-Z]/ : /[a-z1-9]/).test(char)
    ? char : `0${char.codePointAt(0)!.toString(16)}Z`).join("");
}

export class UnrealSettings {
  private readonly fields = new Map<IrProp, { key: string; entity: string; field: Field }>();

  constructor(entities: IrEntity[]) {
    for (const entity of entities) for (const prop of entity.props) {
      const field = literalField(prop);
      if (!field) continue;
      const key = `${field.type === "bool" ? "bRj" : "Rj"}_${keyPart(entity.name, true)}_${keyPart(prop.name, false)}`;
      this.fields.set(prop, { key, entity: entity.name, field });
    }
  }

  get enabled(): boolean { return this.fields.size > 0; }

  initializer(prop: IrProp): string | undefined {
    const setting = this.fields.get(prop);
    return setting?.field.box(`Defaults->${setting.key}`);
  }

  header(module: string): string {
    const lines = ["#pragma once", '#include "CoreMinimal.h"', '#include "Engine/DeveloperSettings.h"', '#include "RjGameplaySettings.generated.h"', "",
      'UCLASS(Config=Game, DefaultConfig, BlueprintType, meta=(DisplayName="RuoJing Gameplay"))',
      `class ${module.toUpperCase()}_API URjGameplaySettings : public UDeveloperSettings {`, "  GENERATED_BODY()", "public:"];
    for (const [prop, { key, entity, field }] of this.fields) {
      const limit = field.type === "int64" ? ', ClampMin="-9007199254740991", ClampMax="9007199254740991"' : "";
      const display = JSON.stringify(`${entity}.${prop.name}`);
      lines.push(`  UPROPERTY(Config, EditAnywhere, BlueprintReadOnly, Category=${JSON.stringify(entity)}, meta=(DisplayName=${display}${limit}))`,
        `  ${field.type} ${key} = ${field.initial};`, "");
    }
    return [...lines, "};", ""].join("\n");
  }
}
