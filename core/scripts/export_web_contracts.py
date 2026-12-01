"""Print the creator HTTP and WebSocket schemas and the offline runtime catalog."""
import json
from copy import deepcopy

from pydantic import TypeAdapter

from ruojing.app import app
from ruojing.events import ConnectionReady, EventFrame, Ping, Pong, ResyncFrame
from ruojing.runtime.adapters import RUNTIME_CONTRACTS


def main():
    document = deepcopy(app.openapi())
    # WebSocket messages have no HTTP operations. Include their schemas as components.
    frames = (EventFrame, ConnectionReady, ResyncFrame, Ping, Pong)
    _, schemas = TypeAdapter.json_schemas(
        [(model.__name__, "serialization", TypeAdapter(model)) for model in frames],
        ref_template="#/components/schemas/{model}",
    )
    components = document.setdefault("components", {}).setdefault("schemas", {})
    if components.keys() & schemas["$defs"].keys():
        raise ValueError("WebSocket schema name collides with an HTTP schema")
    components.update(schemas["$defs"])
    # Object keys are canonical; the catalog array retains the runtime picker's display order.
    catalog = [(name, contract.model_dump(mode="json")) for name, contract in RUNTIME_CONTRACTS.items()]
    print(json.dumps({"openapi": document, "runtimes": catalog}, sort_keys=True))


if __name__ == "__main__":
    main()
