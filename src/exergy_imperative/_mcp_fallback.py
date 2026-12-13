"""Minimal stdlib-only stand-in for ``exergy_analyst.mcp_kit``.

Every Exergy Lab package can be installed on its own, outside the monorepo.
When ``exergy_analyst`` is not importable, ``mcp_server`` falls back to this
module so the server still speaks JSON-RPC 2.0 over stdio with zero
third-party dependencies. It mirrors the kit's public contract; the shared
kit is authoritative whenever both are available.
"""

from __future__ import annotations

import collections.abc
import inspect
import json
import sys
import types
import typing
from typing import Any, Callable, Mapping

PROTOCOL_VERSION = "2024-11-05"
_JSON_TYPES = {
    str: "string",
    int: "integer",
    float: "number",
    bool: "boolean",
    dict: "object",
    list: "array",
    tuple: "array",
    type(None): "null",
}


class MCPError(Exception):
    """A JSON-RPC error with a stable numeric code."""

    code = -32603

    def __init__(self, message: str, *, code: int | None = None) -> None:
        super().__init__(str(message))
        self.message = str(message)
        if code is not None:
            self.code = code


class InvalidParams(MCPError):
    code = -32602


class MethodNotFound(MCPError):
    code = -32601


class ToolNotFound(MethodNotFound):
    def __init__(self, name: Any) -> None:
        super().__init__(f"Unknown tool '{name}'")


def _annotation_schema(annotation: Any) -> dict[str, Any]:
    if annotation is inspect.Parameter.empty or annotation is Any:
        return {"type": "object"}
    origin, args = typing.get_origin(annotation), typing.get_args(annotation)
    if origin in (typing.Union, types.UnionType):
        variants = [item for item in args if item is not type(None)]
        schema = (
            _annotation_schema(variants[0])
            if len(variants) == 1
            else {"anyOf": [_annotation_schema(item) for item in variants]}
        )
        return {"anyOf": [schema, {"type": "null"}]} if type(None) in args else schema
    if origin in (list, tuple, set, frozenset):
        item = _annotation_schema(args[0]) if args else {}
        return {"type": "array", "items": item} if item else {"type": "array"}
    if isinstance(annotation, type) and issubclass(annotation, collections.abc.Mapping):
        return {"type": "object"}
    return {"type": _JSON_TYPES.get(annotation, "object")}


def schema_for(handler: Callable[..., Any]) -> dict[str, Any]:
    """Derive an MCP input schema from a handler's typed signature."""
    try:
        signature = inspect.signature(handler)
        hints = typing.get_type_hints(handler)
    except Exception:
        hints = {}
        try:
            signature = inspect.signature(handler)
        except (TypeError, ValueError):
            return {"type": "object", "properties": {}, "additionalProperties": False}
    properties: dict[str, Any] = {}
    required: list[str] = []
    for name, parameter in signature.parameters.items():
        if parameter.kind in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD):
            continue
        schema = _annotation_schema(hints.get(name, parameter.annotation))
        default = parameter.default
        if default is inspect.Parameter.empty:
            required.append(name)
        elif isinstance(default, (str, int, float, bool, list, dict, type(None))):
            schema = {**schema, "default": default}
        properties[name] = schema
    result: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        result["required"] = required
    return result


def tool_result(payload: Any, *, is_error: bool = False) -> dict[str, Any]:
    text = json.dumps(payload, indent=None if is_error else 2, default=str)
    return {"content": [{"type": "text", "text": text}], "isError": bool(is_error)}


class ToolSpec:
    __slots__ = ("name", "description", "input_schema", "handler", "annotations")

    def __init__(
        self,
        name: str,
        handler: Callable[..., Any],
        *,
        description: str | None = None,
        input_schema: Mapping[str, Any] | None = None,
        annotations: Mapping[str, Any] | None = None,
    ) -> None:
        self.name = name
        self.handler = handler
        doc = (getattr(handler, "__doc__", "") or "").strip()
        self.description = description or (doc.splitlines()[0].strip() if doc else name)
        self.input_schema = dict(input_schema) if input_schema else schema_for(handler)
        self.annotations = dict(annotations) if annotations else None

    def as_dict(self) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
        }
        if self.annotations:
            entry["annotations"] = dict(self.annotations)
        return entry

    def prepare_arguments(self, arguments: Mapping[str, Any]) -> dict[str, Any]:
        values = dict(arguments)
        if self.input_schema.get("additionalProperties") is False:
            allowed = self.input_schema.get("properties") or {}
            unexpected = sorted(set(values) - set(allowed))
            if unexpected:
                raise InvalidParams(
                    f"Unsupported arguments for '{self.name}': {unexpected}. "
                    f"Supported arguments: {sorted(allowed)}."
                )
            missing = [
                key
                for key in self.input_schema.get("required", ())
                if key not in values
            ]
            if missing:
                raise InvalidParams(
                    f"Missing required arguments for '{self.name}': {missing}."
                )
        return values


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def tool(
        self,
        handler: Callable[..., Any] | None = None,
        *,
        name: str | None = None,
        description: str | None = None,
        input_schema: Mapping[str, Any] | None = None,
        annotations: Mapping[str, Any] | None = None,
    ) -> Any:
        def register(fn: Callable[..., Any]) -> Callable[..., Any]:
            self.add(
                name or fn.__name__,
                fn,
                description=description,
                input_schema=input_schema,
                annotations=annotations,
            )
            return fn

        return register if handler is None else register(handler)

    def add(
        self,
        name: str,
        handler: Callable[..., Any],
        *,
        description: str | None = None,
        input_schema: Mapping[str, Any] | None = None,
        annotations: Mapping[str, Any] | None = None,
    ) -> ToolSpec:
        if name in self._tools:
            raise ValueError(f"Duplicate MCP tool: {name}")
        spec = ToolSpec(
            name,
            handler,
            description=description,
            input_schema=input_schema,
            annotations=annotations,
        )
        self._tools[name] = spec
        return spec

    def names(self) -> list[str]:
        return list(self._tools)

    def list_tools(self) -> list[dict[str, Any]]:
        return [spec.as_dict() for spec in self._tools.values()]

    def call_tool(self, name: Any, arguments: Any) -> dict[str, Any]:
        spec = self._tools.get(name) if isinstance(name, str) else None
        if spec is None:
            raise ToolNotFound(name)
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, Mapping):
            raise InvalidParams("tools/call arguments must be an object")
        values = spec.prepare_arguments(arguments)
        try:
            return tool_result(spec.handler(**values))
        except MCPError as exc:
            return tool_result({"error": exc.message}, is_error=True)
        except Exception as exc:
            return tool_result({"error": str(exc)}, is_error=True)


class Server:
    def __init__(
        self,
        name: str,
        *,
        version: str = "1.0.0",
        instructions: str | None = None,
        protocol_version: str = PROTOCOL_VERSION,
        capabilities: Mapping[str, Any] | None = None,
    ) -> None:
        self.name = name
        self.version = version
        self.instructions = instructions
        self.protocol_version = protocol_version
        self.capabilities = dict(capabilities) if capabilities else {"tools": {}}
        self.registry = ToolRegistry()

    def tool(self, handler: Callable[..., Any] | None = None, **options: Any) -> Any:
        return self.registry.tool(handler, **options)

    def add_tool(
        self, name: str, handler: Callable[..., Any], **options: Any
    ) -> ToolSpec:
        return self.registry.add(name, handler, **options)

    def tool_names(self) -> list[str]:
        return self.registry.names()

    def handle_message(self, message: Any) -> dict[str, Any] | None:
        if not isinstance(message, Mapping):
            raise InvalidParams("JSON-RPC message must be an object")
        method = message.get("method")
        request_id = message.get("id")
        if method is None or request_id is None:
            return None
        try:
            result = self.dispatch(str(method), message.get("params") or {})
        except MCPError as exc:
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": exc.code, "message": exc.message},
            }
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    def dispatch(self, method: str, params: Any) -> Any:
        if method == "initialize":
            result: dict[str, Any] = {
                "protocolVersion": self.protocol_version,
                "capabilities": self.capabilities,
                "serverInfo": {"name": self.name, "version": self.version},
            }
            if self.instructions:
                result["instructions"] = self.instructions
            return result
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": self.registry.list_tools()}
        if method == "tools/call":
            if not isinstance(params, Mapping):
                raise InvalidParams("tools/call params must be an object")
            return self.registry.call_tool(params.get("name"), params.get("arguments"))
        raise MethodNotFound(f"Method not found: {method}")

    def run(self, transport: str = "stdio") -> int:
        if transport != "stdio":
            raise ValueError(
                f"Unsupported transport {transport!r}; this server speaks stdio."
            )
        return serve_stdio(self)

    def run_stdio(self, stdin: Any = None, stdout: Any = None) -> int:
        return serve_stdio(self, stdin, stdout)


def _read_content_length(stream: Any, first_line: bytes) -> int:
    length = 0
    line: bytes | None = first_line
    while line and line not in (b"\r\n", b"\n"):
        text = line.decode("ascii", "replace").strip()
        if not text:
            break
        key, _, value = text.partition(":")
        if key.strip().lower() == "content-length":
            try:
                length = int(value.strip())
            except ValueError as exc:
                raise InvalidParams(f"Invalid Content-Length: {value.strip()}") from exc
        line = stream.readline()
    if length <= 0:
        raise InvalidParams("Missing Content-Length header")
    return length


def serve_stdio(server: Server, stdin: Any = None, stdout: Any = None) -> int:
    """Serve one server over stdio until EOF and return a process exit code."""
    in_stream = stdin if stdin is not None else sys.stdin.buffer
    out_stream = stdout if stdout is not None else sys.stdout.buffer
    while True:
        line = in_stream.readline()
        if not line:
            return 0
        stripped = line.strip()
        if not stripped:
            continue
        header_framed = stripped.lower().startswith(b"content-length:")
        request_id: Any = None
        try:
            raw = (
                in_stream.read(_read_content_length(in_stream, stripped))
                if header_framed
                else stripped
            )
            message = json.loads(
                raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw
            )
            if not isinstance(message, dict):
                raise InvalidParams("JSON-RPC message must be an object")
            request_id = message.get("id")
            response = server.handle_message(message)
        except json.JSONDecodeError as exc:
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Invalid JSON: {exc.msg}"},
            }
        except MCPError as exc:
            response = {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": exc.code, "message": exc.message},
            }
        if response is None:
            continue
        body = json.dumps(response, default=str).encode("utf-8")
        if header_framed:
            out_stream.write(
                f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body
            )
        else:
            out_stream.write(body + b"\n")
        out_stream.flush()
