// rjc —— 若境 DSL 编译器 CLI。
//   node rjc check <dir|file.rj ...>        编译检查，stdout 输出 JSON 诊断
//   node rjc build <dir> --target web|godot|cocos|unreal --out <dir>   编译并写出生成物
//   node rjc outline <dir|file.rj ...>      只输出结构大纲（省 token）
//   node rjc plan-edit                      stdin 读 {inputs, natives, edits}，返回数值属性的字节级编辑计划，不写文件
//   node rjc properties                     stdin 读 {inputs}，返回可编辑的数值字面量及源文件
//   node rjc entity-locations               stdin 读 {inputs}，返回实体声明的位置与标签
//   node rjc trace <dir> --out <file>       用脚本化输入执行 Web 生成物，写出逐帧逻辑状态
//   node rjc compare <a.json> <b.json>      比较两条轨迹（跨引擎一致性）
//   node rjc bots <dir> [--runs N] [--persona JSON]   无头批量试玩，报告运行期问题（RJD5xxx）与各策略胜负
//   node rjc bots <dir> --reward-state score [--strategy seek] [--persona JSON]   按行为配置测量奖励
//   node rjc bots <dir> --replay <file>     以报告里的固定种子和逻辑输入重放运行期异常
// 所有结果以 JSON 写 stdout（{ok, diagnostics, outputs, error}），诊断行号指回 .rj 源。
import { createHash } from "node:crypto";
import { existsSync, lstatSync, readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { basename, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { compileProject, entityLocations, outline } from "./api.ts";
import type { CompileInput } from "./api.ts";
import { writeOutputs } from "./output.ts";
import { parseSource } from "./parse.ts";
import { compareTraces, DEFAULT_SCRIPT, webTrace } from "./trace.ts";
import { replayBotCrash, resolveBotPersona, runBots, type BotOptions } from "./bots.ts";
import { parseBotRoute } from "./bot-replay.ts";
import { formatSource } from "./format.ts";
import { writeFormattedSource } from "./source-output.ts";
import type { TraceScript } from "./trace.ts";
import { parseTypeScript } from "./typescript.ts";
import { ueModule } from "./gen/ue.ts";
import { DSL_TARGETS, BUILD_CAPABILITIES } from "./capabilities.ts";
import { unrealAssets } from "./unreal-assets.ts";
import { DiagnosticError } from "./diag.ts";
import type { Diagnostic } from "./diag.ts";
import { diagnosticHelp } from "./diagnostics.ts";
import { listPropertyValues, planPropertyEdit } from "./property-edit.ts";

const parseInput: typeof parseSource = (source, file, diagnostics) =>
  file.endsWith(".rj.ts") ? parseTypeScript(source, file, diagnostics) : parseSource(source, file, diagnostics);

function assetFiles(root: string, prefix = "assets"): Map<string, Uint8Array> {
  const files = new Map<string, Uint8Array>();
  const dir = join(root, prefix);
  if (!existsSync(dir)) return files;
  if (lstatSync(dir).isSymbolicLink()) throw Error(`Asset directory is a symbolic link: ${prefix}`);
  for (const name of readdirSync(dir).sort()) {
    const path = join(dir, name), relative = prefix + "/" + name;
    if (lstatSync(path).isSymbolicLink()) throw Error(`Asset is a symbolic link: ${relative}`);
    if (statSync(path).isDirectory()) for (const entry of assetFiles(root, relative)) files.set(...entry);
    else files.set(relative, readFileSync(path));
  }
  return files;
}

export function collectInputs(paths: string[]): CompileInput[] {
  const files: CompileInput[] = [];
  for (const p of paths) {
    if (statSync(p).isDirectory()) {
      for (const name of readdirSync(p).sort()) {
        if (name.endsWith(".rj") || name.endsWith(".rj.ts")) files.push({ path: name, source: readFileSync(join(p, name), "utf-8") });
      }
    } else {
      files.push({ path: basename(p), source: readFileSync(p, "utf-8") });
    }
  }
  return files;
}

function botEvidence(inputs: CompileInput[], options: unknown) {
  const compiler = fileURLToPath(import.meta.url);
  if (basename(compiler) !== "rjc.mjs" || process.execArgv.length || process.env.NODE_OPTIONS) return undefined;
  // The bundled compiler includes the Web generator, runtime, and bot policies.
  const files = Object.fromEntries(inputs.map(({ path, source }) => [path, createHash("sha256").update(source).digest("hex")]));
  const key = createHash("sha256").update(readFileSync(compiler)).update(JSON.stringify([
    process.versions, process.platform, process.arch, options, files,
  ])).digest("hex");
  return { key, files };
}

// extern fn 的手写实现：native/<目标>/<函数名>.<扩展名>，编译时拷到生成工程里的固定位置。
const NATIVE: Record<string, { extensions: string[]; output: (fn: string) => string }> = {
  web: { extensions: [".js", ".mjs"], output: fn => `src/native/${fn}.js` },
  godot: { extensions: [".gd"], output: fn => `native/${fn}.gd` },
  cocos: { extensions: [".ts"], output: fn => `assets/scripts/native/${fn}.ts` },
  unreal: { extensions: [".cpp"], output: fn => `Source/__MODULE__/native/${fn}.cpp` },
};

/** 目标平台已有的 native 实现：函数名 → 源文件路径。 */
export function nativeFiles(dir: string, target: string): Map<string, string> {
  const nativeDir = join(dir, "native", target);
  const found = new Map<string, string>();
  const extensions = NATIVE[target]?.extensions ?? [];
  if (existsSync(nativeDir)) {
    for (const name of readdirSync(nativeDir).sort()) {
      const extension = extensions.find(e => name.endsWith(e));
      if (extension && !found.has(name.slice(0, -extension.length))) found.set(name.slice(0, -extension.length), join(nativeDir, name));
    }
  }
  return found;
}

function projectDreamShader(out: string): boolean {
  if (!existsSync(out)) return false;
  const projects = readdirSync(out, { withFileTypes: true }).filter(file => file.isFile() && file.name.endsWith(".uproject"));
  if (projects.length === 1) {
    const project = JSON.parse(readFileSync(join(out, projects[0]!.name), "utf8").replace(/^\uFEFF/, ""));
    const entry = project.Plugins?.find((plugin: { Name: string }) => plugin.Name?.toLowerCase() === "dreamshader");
    if (entry) return entry.Enabled === true;
  }
  const descriptor = join(out, "Plugins", "DreamShader", "DreamShader.uplugin");
  return existsSync(descriptor) && JSON.parse(readFileSync(descriptor, "utf8").replace(/^\uFEFF/, "")).EnabledByDefault !== false;
}

function main(argv: string[]): number | Promise<number> {
  const [cmd, ...rest] = argv;
  const flag = (name: string, fallback = ""): string => {
    const i = rest.indexOf("--" + name);
    return i >= 0 ? (rest[i + 1] ?? fallback) : fallback;
  };
  const flagValueIdx = new Set<number>();
  rest.forEach((a, i) => { if (a.startsWith("--")) flagValueIdx.add(i + 1); });
  const paths = rest.filter((a, i) => !a.startsWith("--") && !flagValueIdx.has(i));
  try {
    if (cmd === "plan-edit") {
      const result = planPropertyEdit(JSON.parse(readFileSync(0, "utf8")), parseInput);
      process.stdout.write(JSON.stringify(result) + "\n");
      return result.ok ? 0 : 1;
    }
    if (cmd === "properties") {
      const { inputs } = JSON.parse(readFileSync(0, "utf8"));
      const result = listPropertyValues(inputs, parseInput);
      process.stdout.write(JSON.stringify(result) + "\n");
      return result.ok ? 0 : 1;
    }
    if (cmd === "entity-locations") {
      const { inputs } = JSON.parse(readFileSync(0, "utf8"));
      process.stdout.write(JSON.stringify({ ok: true, entities: entityLocations(inputs, parseInput) }) + "\n");
      return 0;
    }
    if (cmd === "capabilities") {
      process.stdout.write(JSON.stringify({ ok: true, ...BUILD_CAPABILITIES }, null, 1) + "\n");
      return 0;
    }
    if (cmd === "explain") {
      const diagnostic = paths.length === 1 ? diagnosticHelp(paths[0]!) : undefined;
      if (!diagnostic) throw Error("用法: rjc explain <已注册的 RJD 编码>");
      process.stdout.write(JSON.stringify({ ok: true, diagnostic }, null, 1) + "\n");
      return 0;
    }
    if (cmd === "check" || cmd === "build") {
      if (!paths.length) throw new Error(`用法: rjc ${cmd} <工程目录|文件.rj ...>`);
      const dirs = paths.filter(p => statSync(p).isDirectory());
      const root = dirs[0] ?? (paths[0] ? join(paths[0], "..") : ".");
      const target = flag("target", "web");
      const out = flag("out", join(root, "export", target));
      const materialMode = flag("ue-materials");
      if (rest.includes("--ue-materials") && (target !== "unreal" || !["native", "dreamshader"].includes(materialMode))) {
        throw Error("--ue-materials native|dreamshader 仅适用于 --target unreal");
      }
      const dreamShader = materialMode === "dreamshader" || (!materialMode && cmd === "build" && target === "unreal" && projectDreamShader(out));
      const inputs = collectInputs(paths);
      if (!inputs.length) throw new Error("没有找到 .rj 源文件");
      const natives = nativeFiles(root, target);
      const result = compileProject(inputs, target, new Set(natives.keys()), parseInput, { dreamShader });
      const assets = result.ok ? assetFiles(root) : new Map<string, Uint8Array>();
      const assetBundle = target === "unreal" && result.ok && result.ir ? unrealAssets(result.ir, assets) : undefined;
      if (assetBundle) {
        result.diagnostics.push(...assetBundle.diagnostics);
        result.ok = !result.diagnostics.some(d => d.severity === "error");
      }
      if (cmd === "build" && result.ok) {
        const files = new Map<string, string | Uint8Array>(result.files.map(f => [f.path, f.content]));
        // Cocos 的动态加载资源必须放在 assets/resources 下（resources.load 约定）；
        // UE 的模型/音频按 /Game/Imported/ 路径引用，原始文件放 Content/Imported 供编辑器导入
        const assetPrefix = DSL_TARGETS.find(t => t.id === target)!.asset_directory;
        for (const [path, content] of assets) {
          files.set(`${assetPrefix}/${path.slice("assets/".length)}`, content);
        }
        if (assetBundle) for (const entry of assetBundle.files) files.set(...entry);
        // 拷贝目标平台的 native 实现与音频/贴图资产引用（保持目录结构）
        for (const [fn, file] of natives) {
          const out = NATIVE[target]!.output(fn).replace("__MODULE__", ueModule(result.ir?.name ?? "RuoJingGame"));
          files.set(out, readFileSync(file));
        }
        const seeds = new Map(result.seeds.map(f => [f.path, f.content]));
        let outputs: string[];
        try {
          outputs = writeOutputs(out, files, seeds);
        } catch (error) {
          return fail(error, result.diagnostics);
        }
        process.stdout.write(JSON.stringify({ ok: true, diagnostics: result.diagnostics, outputs, out, target, dimension: result.ir?.dimension }, null, 1) + "\n");
        return 0;
      }
      process.stdout.write(JSON.stringify({ ok: result.ok, diagnostics: result.diagnostics, outputs: [] }, null, 1) + "\n");
      return result.ok ? 0 : 1;
    }
    if (cmd === "fmt") {
      if (!paths.length) throw new Error("用法: rjc fmt <文件.rj|工程目录> [--write]");
      const write = rest.includes("--write");
      const targets: { path: string; file: string; fromDir: boolean }[] = [];
      for (const p of paths) {
        if (statSync(p).isDirectory()) {
          for (const name of readdirSync(p).sort()) {
            if (name.endsWith(".rj") || name.endsWith(".rj.ts")) targets.push({ path: name, file: join(p, name), fromDir: true });
          }
        } else {
          targets.push({ path: basename(p), file: p, fromDir: false });
        }
      }
      const diagnostics = [];
      const files = [];
      let ok = true;
      for (const t of targets) {
        if (t.fromDir && t.path.endsWith(".rj.ts")) {
          files.push({ path: t.path, ok: true, changed: false, skipped: "rj.ts" });
          continue;
        }
        const source = readFileSync(t.file, "utf-8");
        const result = formatSource(source, t.path);
        diagnostics.push(...result.diagnostics);
        const changed = result.ok && result.text !== source;
        if (!result.ok) ok = false;
        if (write && changed) writeFormattedSource(t.file, source, result.text);
        files.push({ path: t.path, ok: result.ok, changed });
      }
      process.stdout.write(JSON.stringify({ ok, files, diagnostics, written: write }, null, 1) + "\n");
      return ok ? 0 : 1;
    }
    if (cmd === "outline") {
      if (!paths.length) throw new Error("用法: rjc outline <工程目录|文件.rj ...>");
      const inputs = collectInputs(paths);
      const { text, diagnostics } = outline(inputs, parseInput);
      process.stdout.write(JSON.stringify({ ok: !diagnostics.some(d => d.severity === "error"), text, diagnostics }, null, 1) + "\n");
      return 0;
    }
    if (cmd === "trace") {
      // 在 Node 里执行 Web 生成物并输出逐帧逻辑状态；--script-out 写出所用脚本，供其他引擎用同一串输入重放
      const root = paths[0];
      if (!root || !existsSync(root)) throw new Error("用法: rjc trace <工程目录|文件.rj> --out <轨迹.json> [--script <脚本.json>] [--script-out <脚本.json>]");
      const out = flag("out");
      if (!out) throw new Error("rjc trace 需要 --out <轨迹.json>");
      const inputs = collectInputs([root]);
      if (!inputs.length) throw new Error("没有找到 .rj 源文件");
      // 只执行编译器自己生成的代码：extern 的手写实现不在一致性保证范围内，也不该脱离浏览器沙箱在 Node 里运行
      const result = compileProject(inputs, "web", new Set(), parseInput);
      if (result.ir?.native.length) {
        process.stdout.write(JSON.stringify({ ok: false, skipped: "extern", error: `工程含 extern fn（${result.ir.native.join("、")}），不做跨引擎轨迹比对` }, null, 1) + "\n");
        return 1;
      }
      if (!result.ok) {
        process.stdout.write(JSON.stringify({ ok: false, diagnostics: result.diagnostics }, null, 1) + "\n");
        return 1;
      }
      if (result.ir?.observesModelPlayback) {
        process.stdout.write(JSON.stringify({ ok: false, skipped: "model_playback",
          error: "modelPlaying 依赖模型的实际加载和播放，不能用 Node 逻辑替身做跨引擎轨迹比对" }, null, 1) + "\n");
        return 1;
      }
      const script: TraceScript = flag("script") ? JSON.parse(readFileSync(flag("script"), "utf-8")) : DEFAULT_SCRIPT;
      const files = new Map<string, string | Uint8Array>(result.files.map(f => [f.path, f.content]));
      return webTrace(files, script).then(trace => {
        writeFileSync(out, JSON.stringify(trace));
        if (flag("script-out")) writeFileSync(flag("script-out"), JSON.stringify(script));
        process.stdout.write(JSON.stringify({ ok: true, frames: trace.frames.length, out }, null, 1) + "\n");
        return 0;
      });
    }
    if (cmd === "bots") {
      // 无头试玩：同 trace 一样只执行编译器自己生成的代码，含 extern 或依赖模型播放的工程跳过
      const root = paths[0];
      if (!root || !existsSync(root)) throw new Error("用法: rjc bots <工程目录|文件.rj> [--runs N] [--seconds S] [--seed N] [--budget-ms N] [--replay 报告.json]");
      const number = (name: string): number | undefined => {
        if (!rest.includes("--" + name)) return undefined;
        const value = Number(flag(name));
        if (!Number.isFinite(value) || value <= 0) throw new Error(`--${name} 须为正数`);
        return value;
      };
      const options = { runs: number("runs"), seconds: number("seconds"), seed: number("seed"), budgetMs: number("budget-ms") };
      if (options.runs !== undefined && !Number.isSafeInteger(options.runs)) throw new Error("--runs 须为正的安全整数");
      if (options.seconds !== undefined && options.seconds > 600) throw new Error("--seconds 不能超过 600");
      const inputs = collectInputs([root]);
      if (!inputs.length) throw new Error("没有找到 .rj 源文件");
      const strategy = flag("strategy", "seek");
      const rewardState = flag("reward-state");
      if (strategy !== "seek" && strategy !== "idle" && strategy !== "random") throw Error("未知试玩策略");
      if ((rest.includes("--reward-state") || rest.includes("--strategy")) &&
          (!rewardState || rewardState.startsWith("--"))) throw Error("体验测量需要 --reward-state");
      const replay = flag("replay");
      let persona: ReturnType<typeof resolveBotPersona> | undefined;
      if (rest.includes("--persona")) {
        if (rest.includes("--replay")) throw Error("--persona 不能与 --replay 一起使用");
        const value = flag("persona");
        if (!value || value.startsWith("--")) throw Error("--persona 需要 JSON 对象");
        let parsed: unknown;
        try {
          parsed = JSON.parse(value);
        } catch {
          throw Error("--persona 需要有效的 JSON 对象");
        }
        persona = resolveBotPersona(parsed);
      }
      if (rest.includes("--replay") && !replay) throw Error("--replay 需要报告或路线 JSON 文件");
      const evidence = !replay && rest.includes("--reuse-key")
        ? botEvidence(inputs, [options, strategy, rewardState, ...(persona ? [persona] : [])]) : undefined;
      if (evidence && evidence.key === flag("reuse-key")) {
        process.stdout.write(JSON.stringify({ ok: true, diagnostics: [], reusedKey: evidence.key }) + "\n");
        return 0;
      }
      const result = compileProject(inputs, "web", new Set(), parseInput);
      if (result.ir?.native.length) {
        process.stdout.write(JSON.stringify({ ok: true, skipped: "extern", reason: `工程含 extern fn（${result.ir.native.join("、")}），原生实现只在浏览器里运行，不做无头试玩` }, null, 1) + "\n");
        return 0;
      }
      if (!result.ok || !result.ir) {
        process.stdout.write(JSON.stringify({ ok: false, diagnostics: result.diagnostics }, null, 1) + "\n");
        return 1;
      }
      if (result.ir.observesModelPlayback) {
        process.stdout.write(JSON.stringify({ ok: true, skipped: "model_playback", reason: "modelPlaying 依赖模型的实际加载和播放，Node 替身里模型不会加载，不做无头试玩" }, null, 1) + "\n");
        return 0;
      }
      const files = result.files.map(f => [f.path, f.content] as [string, string]);
      if (replay) {
        const saved = JSON.parse(readFileSync(replay, "utf-8").trimStart());
        const route = parseBotRoute(saved?.details?.reproduction?.route ?? saved?.reproduction?.route ?? saved?.route ?? saved);
        return replayBotCrash(files, route).then(report => {
          process.stdout.write(JSON.stringify(report, null, 1) + "\n");
          return report.ok ? 0 : 1;
        });
      }
      const defined = Object.fromEntries(Object.entries(options).filter(([, v]) => v !== undefined));
      const experience: BotOptions["experience"] = rewardState ? { strategy, rewardState } : undefined;
      return runBots(result.ir, files, {
        ...defined, ...(persona ? { persona } : {}), ...(experience ? { experience } : { reproduce: true }),
      }).then(report => {
        process.stdout.write(JSON.stringify({ ...report, ...(evidence && !report.truncated ? { evidence } : {}) }, null, 1) + "\n");
        return report.ok ? 0 : 1;
      });
    }
    if (cmd === "compare") {
      if (paths.length !== 2) throw new Error("用法: rjc compare <轨迹A.json> <轨迹B.json>");
      const [a, b] = paths.map(p => JSON.parse(readFileSync(p, "utf-8")));
      const result = compareTraces(a, b);
      process.stdout.write(JSON.stringify({ ...result, a: a.runtime, b: b.runtime }, null, 1) + "\n");
      return result.ok ? 0 : 1;
    }
    if (cmd === "version") { process.stdout.write("rjc 0.2.0\n"); return 0; }
    throw new Error(`未知命令 ${cmd}（check/build/outline/properties/entity-locations/plan-edit/fmt/explain/trace/compare/bots/capabilities/version）`);
  } catch (error) {
    return fail(error);
  }
}

function fail(error: unknown, previous: Diagnostic[] = []): number {
  const diagnostics = [...previous, ...(error instanceof DiagnosticError ? error.diagnostics : [])];
  process.stdout.write(JSON.stringify({ ok: false, error: String((error as Error).message ?? error), diagnostics }) + "\n");
  return 1;
}

if (import.meta.url === `file://${process.argv[1]}` || import.meta.url === pathToFileURL(process.argv[1] ?? "").href
    || process.argv[1]?.endsWith("rjc.cjs") || process.argv[1]?.endsWith("rjc.mjs") || process.argv[1]?.endsWith("cli.ts")) {
  // trace 是异步的；await 之后再定退出码，执行生成物时抛出的异常同样以 JSON 报告
  process.exitCode = await Promise.resolve().then(() => main(process.argv.slice(2))).catch(fail);
}
