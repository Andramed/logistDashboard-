"""Produce tipurile pentru interfața Toyota din subsetul OpenAPI folosit de pilot."""
from pathlib import Path
import argparse
import json

ROOT = Path(__file__).resolve().parent
DEST = ROOT / "web/src/api/contract.ts"


def type_of(field):
    if "$ref" in field:
        return field["$ref"].split("/")[-1]
    if "enum" in field:
        return " | ".join(json.dumps(s) for s in field["enum"])
    if "anyOf" in field:
        return " | ".join(type_of(item) for item in field["anyOf"])
    if field["type"] == "array":
        return "Array<" + type_of(field["items"]) + ">"
    return {"integer": "number", "number": "number", "boolean": "boolean",
            "string": "string", "null": "null"}[field["type"]]


def generate():
    data = json.loads((ROOT / "contract/openapi.json").read_bytes())
    lines = ["// Generat cu python generate_types.py din contract/openapi.json.", ""]
    for name, schema in data["components"]["schemas"].items():
        if schema["type"] != "object" or schema.get("additionalProperties") is not False:
            raise ValueError(f"Schemă nesuportată în {name}")
        lines.append(f"export interface {name} {{")
        for key, field in schema["properties"].items():
            optional = "" if key in schema.get("required", []) else "?"
            lines.append(f"  {key}{optional}: {type_of(field)};")
        lines.extend(["}", ""])
    return "\n".join(lines)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--check", action="store_true")
    code = generate()
    if cli.parse_args().check:
        if not DEST.is_file() or DEST.read_text(encoding="utf-8") != code:
            raise SystemExit("Contract modificat. Rulează python generate_types.py și verifică diferențele.")
        print("OK · Tipurile TypeScript corespund contractului OpenAPI.")
    else:
        DEST.parent.mkdir(parents=True, exist_ok=True)
        DEST.write_text(code, encoding="utf-8", newline="\n")
