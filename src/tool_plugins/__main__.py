"""Export the built-in MCP contract without loading the Flask app or database."""

import json

from . import registry

if __name__ == "__main__":
    print(
        json.dumps({"tools": registry.public_schemas()}, ensure_ascii=False, indent=2)
    )
