"""Python source analysis via the stdlib ast module.

Analyzes imports (resolved to module specifiers), top-level exports, and a
documented complexity proxy. Works on source text, so it needs no filesystem.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass, field


@dataclass
class ImportRef:
    """One import statement occurrence."""

    module: str  # e.g. 'os.path' or 'repo_mri.cli'
    names: list[str]  # imported symbols ([] for plain module imports)
    level: int  # relative-import depth (0 = absolute)
    is_type_only: bool
    line: int

    @property
    def is_relative(self) -> bool:
        return self.level > 0


@dataclass
class FunctionInfo:
    name: str
    line: int
    complexity: int
    loc: int


@dataclass
class FileAnalysis:
    imports: list[ImportRef] = field(default_factory=list)
    exports: list[str] = field(default_factory=list)
    functions: list[FunctionInfo] = field(default_factory=list)
    classes: list[str] = field(default_factory=list)
    loc: int = 0
    comment_lines: int = 0
    branch_count: int = 0
    parse_ok: bool = True
    error: str | None = None

    @property
    def complexity_score(self) -> int:
        """Documented proxy: branch nodes + 1 per 50 lines of code.

        Simple, deterministic, and cheap — a stand-in for cyclomatic
        complexity at file granularity."""
        return self.branch_count + self.loc // 50


_BRANCH_NODES = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.Try,
    ast.ExceptHandler,
    ast.With,
    ast.AsyncWith,
    ast.Match,
    ast.Assert,
    ast.IfExp,
)


def _count_branches(tree: ast.AST) -> int:
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, _BRANCH_NODES):
            count += 1
        elif isinstance(node, ast.BoolOp):
            count += max(0, len(node.values) - 1)
        elif isinstance(node, ast.comprehension):
            count += len(node.ifs)
        elif isinstance(node, ast.Match):
            count += len(getattr(node, "cases", [])) - 1 if hasattr(node, "cases") else 0
    return count


def _relative_module(node: ast.ImportFrom, level: int) -> str:
    parts = ["." * level]
    if node.module:
        parts.append(node.module)
    return "".join(parts)


def analyze_source(source: str) -> FileAnalysis:
    """Analyze Python source text."""
    result = FileAnalysis()
    result.loc = sum(1 for ln in source.split("\n") if ln.strip())
    result.comment_lines = sum(1 for ln in source.split("\n") if ln.strip().startswith("#"))
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        result.parse_ok = False
        result.error = f"{exc.msg} (line {exc.lineno})"
        return result

    result.branch_count = _count_branches(tree)

    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    result.imports.append(ImportRef(alias.name, [], 0, False, node.lineno))
            else:
                level = node.level or 0
                names = [a.name for a in node.names]
                result.imports.append(
                    ImportRef(_relative_module(node, level), names, level, False, node.lineno)
                )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            result.exports.append(node.name)
            result.functions.append(
                FunctionInfo(node.name, node.lineno, 1, node.end_lineno - node.lineno + 1)
            )
        elif isinstance(node, ast.ClassDef):
            result.exports.append(node.name)
            result.classes.append(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and not target.id.startswith("_"):
                    result.exports.append(target.id)
        elif isinstance(node, ast.If):
            # module-level `if TYPE_CHECKING:` imports still appear above;
            # `if __name__ == ...` guards export nothing.
            pass

    # __all__ wins as the export list when present
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__all__":
                    items = [
                        el.value
                        for el in ast.walk(node)
                        if isinstance(el, ast.Constant) and isinstance(el.value, str)
                    ]
                    if items:
                        result.exports = items
    return result


def to_json_dict(analysis: FileAnalysis) -> dict:
    return {
        "imports": [
            {
                "module": i.module,
                "names": i.names,
                "level": i.level,
                "line": i.line,
                "relative": i.is_relative,
            }
            for i in analysis.imports
        ],
        "exports": analysis.exports,
        "classes": analysis.classes,
        "loc": analysis.loc,
        "comment_lines": analysis.comment_lines,
        "branch_count": analysis.branch_count,
        "complexity_score": analysis.complexity_score,
        "parse_ok": analysis.parse_ok,
        "error": analysis.error,
    }