// One manifest is bundled into rjc and the UI and shipped with Python packages.
import capabilities from "../../core/ruojing/engines/build-capabilities.json" with { type: "json" };

export const BUILD_CAPABILITIES = capabilities;
export const DSL_TARGETS = capabilities.exports.dsl;
