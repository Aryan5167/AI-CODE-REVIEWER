"""
Code Chunker — Breaks source files into semantically meaningful pieces.

WHY WE CHUNK:
You can't embed an entire file as one vector — it would lose detail.
Instead, we split code into natural units (functions, classes, methods).
Each chunk gets its own embedding, so when we search "authentication logic,"
we find the specific function, not a 500-line file.

WHY TREE-SITTER:
Python's `ast` module only parses Python. Tree-sitter is a universal parser
used by GitHub, NeoVim, and most modern editors. It gives us a syntax tree
for any language, so we can find functions/classes in Python, JS, and TS
with the same code.

CHUNKING STRATEGY — "Small-to-Big":
We embed small chunks (individual functions) for precise matching,
but store the parent context (class signature) so we can retrieve
richer context when needed. A method like `def validate()` inside
`class AuthMiddleware` gets embedded as the method, but we know
it belongs to AuthMiddleware — so we can pull the whole class if needed.
"""

from dataclasses import dataclass, field
from typing import List, Optional
import tree_sitter_python as tspython
import tree_sitter_javascript as tsjavascript
import tree_sitter_typescript as tstypescript
from tree_sitter import Language, Parser


# -------------------------------------------------------------------
# Language Setup
# Tree-sitter needs a Language object for each grammar.
# These are compiled C libraries that know how to parse each language.
# -------------------------------------------------------------------

PY_LANGUAGE = Language(tspython.language())
JS_LANGUAGE = Language(tsjavascript.language())
TS_LANGUAGE = Language(tstypescript.language_typescript())

LANGUAGE_MAP = {
    "python": PY_LANGUAGE,
    "javascript": JS_LANGUAGE,
    "typescript": TS_LANGUAGE,
}

# Map file extensions to language names
EXTENSION_MAP = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".mjs": "javascript",
    ".cjs": "javascript",
}

# -------------------------------------------------------------------
# What counts as a "chunk" in each language?
# These are the Tree-sitter node types we extract as top-level chunks.
# -------------------------------------------------------------------

# Python: function_definition, class_definition
# JS/TS: function_declaration, class_declaration, arrow functions assigned to variables, etc.
CHUNK_NODE_TYPES = {
    "python": {"function_definition", "class_definition"},
    "javascript": {"function_declaration", "class_declaration", "lexical_declaration", "export_statement"},
    "typescript": {"function_declaration", "class_declaration", "lexical_declaration", "export_statement"},
}

# Methods inside classes — we chunk these separately too
METHOD_NODE_TYPES = {
    "python": {"function_definition"},
    "javascript": {"method_definition"},
    "typescript": {"method_definition"},
}


@dataclass
class CodeChunkData:
    """
    Represents a single chunk of code ready for embedding.

    This is NOT the database model — it's an intermediate representation.
    The indexer will convert this into a CodeChunk ORM object.
    """
    content: str                    # The actual source code
    file_path: str                  # Path within the repo
    chunk_name: str                 # Function/class name
    node_type: str                  # "function", "class", "method"
    language: str                   # "python", "javascript", "typescript"
    line_start: int                 # 0-indexed line number
    line_end: int                   # 0-indexed line number
    parent_name: Optional[str] = None  # Enclosing class name (for methods)
    signature: Optional[str] = None    # Function signature for quick matching


def detect_language(file_path: str) -> Optional[str]:
    """Detect language from file extension. Returns None if unsupported."""
    for ext, lang in EXTENSION_MAP.items():
        if file_path.endswith(ext):
            return lang
    return None


def _get_node_name(node) -> str:
    """
    Extract the name from a Tree-sitter node.
    Works for functions, classes, methods across languages.
    """
    # Most named definitions have a 'name' child node
    for child in node.children:
        if child.type in ("identifier", "property_identifier"):
            return child.text.decode("utf-8")
    return "<anonymous>"


def _get_signature(node, source: bytes, language: str) -> str:
    """
    Extract the function/method signature (first line).
    e.g., "def validate_github_signature(request: Request, ...)"
    """
    start = node.start_byte
    # Find the end of the first line of the node
    first_newline = source.find(b"\n", start)
    if first_newline == -1:
        return source[start:node.end_byte].decode("utf-8")
    return source[start:first_newline].decode("utf-8").strip()


def _is_meaningful_declaration(node, source: bytes) -> bool:
    """
    For JS/TS lexical_declaration and export_statement nodes,
    check if they contain a function/arrow function worth chunking.
    We don't want to chunk simple variable assignments like `const x = 5`.
    """
    text = source[node.start_byte:node.end_byte].decode("utf-8")
    return "=>" in text or "function" in text


def chunk_file(file_path: str, source: str) -> List[CodeChunkData]:
    """
    Parse a source file and extract meaningful code chunks.

    This is the main entry point. Given a file path and its source code,
    it returns a list of CodeChunkData objects — one per function/class/method.

    For files we can't parse (unsupported language), returns a single chunk
    containing the whole file (so it still gets indexed, just less precisely).
    """
    language = detect_language(file_path)

    if language is None:
        # Unsupported language — return whole file as one chunk
        # This handles .json, .yaml, .toml, Dockerfile, etc.
        # Better to have imprecise indexing than no indexing
        return _chunk_as_whole_file(file_path, source)

    source_bytes = source.encode("utf-8")

    # Create a parser for this language
    parser = Parser(LANGUAGE_MAP[language])
    tree = parser.parse(source_bytes)

    chunks = []
    chunk_types = CHUNK_NODE_TYPES.get(language, set())
    method_types = METHOD_NODE_TYPES.get(language, set())

    for node in tree.root_node.children:
        if node.type not in chunk_types:
            continue

        # For JS/TS, skip simple variable declarations (const x = 5)
        if node.type in ("lexical_declaration", "export_statement"):
            if not _is_meaningful_declaration(node, source_bytes):
                continue

        name = _get_node_name(node)
        content = source_bytes[node.start_byte:node.end_byte].decode("utf-8")
        node_type = "class" if "class" in node.type else "function"

        chunks.append(CodeChunkData(
            content=content,
            file_path=file_path,
            chunk_name=name,
            node_type=node_type,
            language=language,
            line_start=node.start_point[0],
            line_end=node.end_point[0],
            signature=_get_signature(node, source_bytes, language),
        ))

        # If this is a class, also chunk its individual methods
        # WHY: A class might be 200 lines. Embedding the whole thing
        # loses detail. But each method is a precise, searchable unit.
        # We keep the parent_name so we know "validate() belongs to AuthMiddleware"
        if node_type == "class":
            for child in _walk_children(node):
                if child.type in method_types:
                    method_name = _get_node_name(child)
                    method_content = source_bytes[child.start_byte:child.end_byte].decode("utf-8")

                    chunks.append(CodeChunkData(
                        content=method_content,
                        file_path=file_path,
                        chunk_name=method_name,
                        node_type="method",
                        language=language,
                        line_start=child.start_point[0],
                        line_end=child.end_point[0],
                        parent_name=name,
                        signature=_get_signature(child, source_bytes, language),
                    ))

    # If we couldn't extract any chunks (e.g., file is all top-level code),
    # fall back to whole-file chunking
    if not chunks:
        return _chunk_as_whole_file(file_path, source)

    return chunks


def _walk_children(node):
    """Recursively walk all children of a node (not just direct children)."""
    for child in node.children:
        yield child
        yield from _walk_children(child)


def _chunk_as_whole_file(file_path: str, source: str) -> List[CodeChunkData]:
    """
    Fallback: treat the entire file as one chunk.
    Used for config files, unsupported languages, or files with
    only top-level code (no functions/classes).
    """
    if not source.strip():
        return []

    # Guess language from extension, default to "text"
    language = detect_language(file_path) or "text"

    return [CodeChunkData(
        content=source,
        file_path=file_path,
        chunk_name=file_path.split("/")[-1],  # filename as chunk name
        node_type="module",
        language=language,
        line_start=0,
        line_end=source.count("\n"),
    )]
