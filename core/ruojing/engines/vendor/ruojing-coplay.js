// Declare a real all-of decision once, before play. Only a time-machine
// copy provides a resolver. Ordinary play always uses the actual booleans.
export function createCoPlay({signal, audio, onPauseForEdit}) {
  const book = new Map();
  const declarations = () => Array.from(book.values());
  const validName = text => typeof text === "string" && text.trim() && text.length <= 80;
  function rule(id, label, conditions, source = "") {
    if (signal.aborted || typeof id !== "string" || !/^[a-z][a-z0-9_]{0,39}$/.test(id)
        || !validName(label) || !Array.isArray(conditions) || !conditions.length || conditions.length > 12
        || !Array.from(conditions).every(validName) || new Set(conditions).size !== conditions.length
        || typeof source !== "string" || book.size >= 16 || book.has(id)) {
      throw Error("Invalid or duplicate GameMind rule: " + id);
    }
    if (window.__ruojingPredicates != null && window.__ruojingPredicates !== declarations) {
      throw Error("Use one GameMind predicate registry per game");
    }
    const keys = Object.freeze([...conditions]);
    book.set(id, Object.freeze({id, label, conditions: keys}));
    window.__ruojingPredicates = declarations;
    window.__rjProductionProbe?.decision?.(id);
    return (...values) => {
      if (values.length !== keys.length || values.some(value => typeof value !== "boolean")) {
        throw Error("Expected one boolean per condition for " + id);
      }
      const passed = values.every(Boolean);
      if (!signal.aborted) window.__rjProductionProbe?.decision?.(id, passed);
      if (signal.aborted || !(window.__ruojingResolveRule || window.__ruojingTraceRule)) return passed;
      const tests = Object.fromEntries(keys.map((key, i) => [key, values[i]]));
      if (typeof window.__ruojingResolveRule === "function") {
        return window.__ruojingResolveRule(id, tests, source) ?? passed;
      }
      window.__ruojingTraceRule?.(label, passed, tests, source);
      return passed;
    };
  }

  // The editor supplies a pausable clock only in a live preview. Recording
  // and replay already own a virtual clock. Exported games keep native time.
  let pause;
  if (window.__ruojingPauseForEdit == null) {
    pause = onPauseForEdit ?? window.__ruojingEditClock?.(signal, audio);
    if (typeof pause === "function") window.__ruojingPauseForEdit = pause;
  }
  signal.addEventListener("abort", () => {
    if (window.__ruojingPredicates === declarations) delete window.__ruojingPredicates;
    if (pause && window.__ruojingPauseForEdit === pause) delete window.__ruojingPauseForEdit;
    book.clear();
  }, {once: true});
  return rule;
}
