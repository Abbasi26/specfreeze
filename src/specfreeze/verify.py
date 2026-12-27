"""Check any Python module against a frozen contract, without a model and without running it.

This is the same static gate the repair loop uses, exposed for code that was
edited by hand or by another tool. It checks that the module compiles; it never
imports or executes it.
"""

from __future__ import annotations

import ast
import json
import tokenize
from dataclasses import dataclass, field
from pathlib import Path

from specfreeze.checks import (
    call_violation_details,
    header_bindings,
    missing_constants,
    module_signature_violation_details,
)
from specfreeze.contract import constant_names, load_contract, signatures_of
from specfreeze.errors import ContractError


@dataclass
class Problem:
    kind: str
    message: str
    line: int | None = None


@dataclass
class VerifyResult:
    module: str
    digest: str
    frozen: bool
    functions: int
    constants: int
    problems: list[Problem] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems

    def as_dict(self) -> dict:
        return {
            "tool": "specfreeze",
            "check": "verify",
            "schema": 1,
            "module": self.module,
            "digest": self.digest,
            "frozen": self.frozen,
            "functions": self.functions,
            "constants": self.constants,
            "ok": self.ok,
            "problems": [
                {"kind": p.kind, "message": p.message, "line": p.line}
                for p in self.problems
            ],
        }


def load_frozen(path: Path) -> dict:
    """Load ``contract.json`` from a run directory or a file path. The digest is checked."""
    path = Path(path)
    target = path / "contract.json" if path.is_dir() else path
    if not target.is_file():
        raise ContractError(f"no contract at {target}")
    try:
        return load_contract(target.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ContractError(f"{target} is not valid JSON: {exc}") from exc
    except (OSError, UnicodeError) as exc:
        raise ContractError(f"cannot read contract {target}: {exc}") from exc
    except ContractError as exc:
        raise ContractError(f"{target}: {exc}") from exc


def verify_source(source: str, contract: dict) -> VerifyResult:
    signatures = signatures_of(contract)
    constants = constant_names(contract)
    result = VerifyResult(
        module=str(contract.get("module") or ""),
        digest=str(contract.get("digest") or ""),
        frozen=bool(contract.get("frozen")),
        functions=len(signatures),
        constants=len(constants),
    )
    if not result.frozen:
        result.problems.append(Problem("not_frozen", "the contract is not frozen; run `specfreeze spec` first"))

    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        result.problems.append(Problem("syntax", f"module does not parse: {exc}", exc.lineno))
        return result

    # Parsing alone omits compiler checks such as return/loop and nonlocal scope.
    try:
        compile(tree, "<module>", "exec", dont_inherit=True)
    except SyntaxError as exc:
        result.problems.append(Problem("syntax", f"module does not compile: {exc.msg}", exc.lineno))
        return result

    for line, message in module_signature_violation_details(source, signatures):
        result.problems.append(Problem("signature", message, line))
    result.problems.extend(_direct_function_rebindings(tree, signatures))
    for message in missing_constants(source, constants):
        result.problems.append(Problem("constant", message))
    result.problems.extend(_constant_changes(tree, contract))
    for line, message in call_violation_details(source, signatures):
        result.problems.append(Problem("call", message, line))

    allowed = set(signatures) | set(header_bindings(contract.get("header") or ""))
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name.startswith("_") or node.name in allowed:
                continue
            kind = "class" if isinstance(node, ast.ClassDef) else "function"
            result.problems.append(
                Problem(
                    "extra_public",
                    f"public {kind} `{node.name}` is not in the contract; make it private (`_{node.name}`) or add it to the spec",
                    node.lineno,
                )
            )
        if isinstance(node, ast.AsyncFunctionDef) and node.name in signatures:
            result.problems.append(
                Problem("signature", f"`{node.name}` is async; the contract freezes a plain function", node.lineno)
            )
    return result


def verify_file(module_path: Path, contract_path: Path) -> VerifyResult:
    contract = load_frozen(contract_path)
    module_path = Path(module_path)
    if not module_path.is_file():
        raise ContractError(f"module not found: {module_path}")
    # Use the same BOM and coding-cookie rules as Python's source reader.
    try:
        with tokenize.open(module_path) as source_file:
            source = source_file.read()
    except (OSError, SyntaxError, UnicodeError) as exc:
        raise ContractError(f"cannot read Python source {module_path}: {exc}") from exc
    return verify_source(source, contract)


def render_text(result: VerifyResult, module_path: str) -> str:
    head = f"{module_path}: contract `{result.module}`"
    if result.digest:
        head += f" (digest {result.digest[:12]})"
    lines = [head]
    if result.ok:
        lines.append(
            f"OK: {result.functions} function(s) and {result.constants} constant(s) match the frozen contract."
        )
    else:
        lines.append(f"{len(result.problems)} problem(s):")
        for problem in result.problems:
            location = f" line {problem.line}" if problem.line is not None else ""
            lines.append(f"  [{problem.kind}]{location}: {problem.message}")
    return "\n".join(lines)


def render_json(result: VerifyResult) -> str:
    return json.dumps(result.as_dict(), indent=2, ensure_ascii=False) + "\n"


def render_markdown(result: VerifyResult, module_path: str) -> str:
    status = "passed" if result.ok else "failed"
    lines = [f"# specfreeze verify: {status}", ""]
    lines.append(f"- **Module**: `{module_path}`")
    lines.append(f"- **Contract**: `{result.module}`")
    if result.digest:
        lines.append(f"- **Digest**: `{result.digest[:12]}`")
    lines.append(f"- **Functions**: {result.functions}")
    lines.append(f"- **Constants**: {result.constants}")
    lines.append("")
    if result.ok:
        lines.append("No problems found.")
    else:
        lines.append(f"{len(result.problems)} problem(s):")
        lines.append("")
        lines.append("| Kind | Message |")
        lines.append("|-----|---------|")
        for problem in result.problems:
            kind = problem.kind
            message = problem.message.replace("|", "\\|")
            location = f"line {problem.line}: " if problem.line is not None else ""
            lines.append(f"| {kind} | {location}{message} |")
    return "\n".join(lines) + "\n"


def parse_pair(value: str) -> tuple[Path, Path]:
    """Split ``module.py=contract`` at the first ``=``. Both sides must be non-empty."""
    module, sep, contract = value.partition("=")
    if not sep or not module.strip() or not contract.strip():
        raise ContractError(f"--pair expects MODULE=CONTRACT, got {value!r}")
    return Path(module.strip()), Path(contract.strip())


def render_json_many(results: list[tuple[str, VerifyResult]]) -> str:
    """One JSON document for several modules, with each input path included."""
    document = {
        "tool": "specfreeze",
        "check": "verify",
        "schema": 1,
        "ok": all(result.ok for _, result in results),
        "results": [{**result.as_dict(), "module_path": path} for path, result in results],
    }
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def _constant_changes(tree: ast.Module, contract: dict) -> list[Problem]:
    frozen: dict[str, str] = {}
    for item in contract.get("constants") or []:
        code = str(item.get("code") or "")
        try:
            parsed = ast.parse(code)
        except SyntaxError:
            continue
        for node in parsed.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
                frozen[item["name"]] = ast.dump(node.value)
    problems = []
    seen: dict[str, list[int]] = {}
    for node in tree.body:
        # Only a plain assignment with the frozen value is a valid binding.
        # Other direct bindings (including unpacking, imports and deletion) may
        # replace or remove the object despite a correct earlier assignment.
        plain_targets = []
        value = None
        if isinstance(node, ast.Assign):
            plain_targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
            value = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.value is not None:
                plain_targets = [node.target.id]
                value = node.value
        bound_names = _direct_bound_names(node)
        for name in dict.fromkeys(bound_names):
            if name not in frozen:
                continue
            if bound_names.count(name) != plain_targets.count(name) or value is None:
                problems.append(Problem(
                    "constant", f"frozen constant `{name}` is rebound or deleted at module level", node.lineno,
                ))
                continue
            seen.setdefault(name, []).extend([node.lineno] * plain_targets.count(name))
            if ast.dump(value) != frozen[name]:
                problems.append(
                    Problem("constant", f"frozen constant `{name}` has a different value than the contract", node.lineno)
                )
    for name, lines in seen.items():
        if len(lines) > 1:
            problems.append(
                Problem("constant", f"frozen constant `{name}` is assigned {len(lines)} times", lines[-1])
            )
    return problems


def _target_names(target: ast.expr) -> list[str]:
    """Names bound by a direct assignment, including unpacking targets."""
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        return [name for item in target.elts for name in _target_names(item)]
    if isinstance(target, ast.Starred):
        return _target_names(target.value)
    return []


def _direct_bound_names(node: ast.stmt) -> list[str]:
    """Explicit direct module bindings/deletions, excluding bare annotations."""
    if isinstance(node, (ast.Assign, ast.Delete)):
        return [name for target in node.targets for name in _target_names(target)]
    if isinstance(node, ast.AugAssign) or (
        isinstance(node, ast.AnnAssign) and node.value is not None
    ):
        return _target_names(node.target)
    if isinstance(node, ast.Import):
        return [alias.asname or alias.name.split(".")[0] for alias in node.names]
    if isinstance(node, ast.ImportFrom):
        return [alias.asname or alias.name for alias in node.names]
    if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
        return [node.name]
    return []


def _direct_function_rebindings(tree: ast.Module, signatures: dict[str, str]) -> list[Problem]:
    """Reject explicit module-level bindings outside the one frozen definition.

    This is not a dynamic data-flow or decorator analysis: nested scopes and
    conditional/indirect writes are outside this direct-statement check.
    """
    problems = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            # Signature/definition counts are handled by the signature check.
            continue
        for name in dict.fromkeys(_direct_bound_names(node)):
            if name in signatures:
                problems.append(Problem(
                    "signature", f"frozen function `{name}` is rebound or deleted at module level", node.lineno,
                ))
    return problems
