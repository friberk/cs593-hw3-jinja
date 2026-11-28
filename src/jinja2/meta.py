"""Functions that expose information about templates that might be
interesting for introspection.
"""

import typing as t

from . import nodes
from .compiler import CodeGenerator
from .compiler import find_undeclared
from .compiler import Frame
from .idtracking import FrameSymbolVisitor
from .idtracking import Symbols
from .idtracking import VAR_LOAD_RESOLVE

if t.TYPE_CHECKING:
    from .environment import Environment


class _ContextSymbols(Symbols):
    """Distinguish conditional fallback loads from reads of a context value."""

    _scoped_nodes = (
        nodes.AssignBlock,
        nodes.CallBlock,
        nodes.FilterBlock,
        nodes.For,
        nodes.Macro,
        nodes.OverlayScope,
        nodes.Scope,
        nodes.With,
    )

    def __init__(
        self, parent: t.Optional[Symbols] = None, level: t.Optional[int] = None
    ) -> None:
        super().__init__(parent, level)
        self.definite_stores: t.Set[str] = set()
        self.early_reads: t.Set[str] = set()
        self.exhaustive_stores: t.Set[str] = set()
        self._scope_reads: t.Dict[nodes.Node, t.Set[str]] = (
            parent._scope_reads if isinstance(parent, _ContextSymbols) else {}
        )

    def copy(self) -> "_ContextSymbols":
        rv = super().copy()
        rv.definite_stores = self.definite_stores.copy()
        rv.early_reads = self.early_reads.copy()
        rv.exhaustive_stores = self.exhaustive_stores.copy()
        return rv

    def store(self, name: str) -> None:
        super().store(name)
        self.definite_stores.add(name)

    def declare_parameter(self, name: str) -> str:
        self.definite_stores.add(name)
        return super().declare_parameter(name)

    def load(self, name: str) -> None:
        super().load(name)
        if name not in self.definite_stores:
            self.early_reads.add(name)

    def branch_update(self, branch_symbols: t.Sequence[Symbols]) -> None:
        branches = t.cast(t.Sequence[_ContextSymbols], branch_symbols)
        definite = set.intersection(*(branch.definite_stores for branch in branches))
        self.exhaustive_stores.update(definite - self.definite_stores)
        self.definite_stores.update(definite)
        for branch in branches:
            self.early_reads.update(branch.early_reads)
        super().branch_update(branch_symbols)

    def track_inner_scope(self, node: nodes.Node, **kwargs: t.Any) -> None:
        # A child can read an outer value before it is overwritten, as in
        # ``{% set x %}{{ x }}{% endset %}``. Reuse the frame visitor so a
        # child's own parameters and local assignments shadow outer names.
        if node not in self._scope_reads:
            self._cache_scope_reads(node)

        self.early_reads.update(self._scope_reads[node] - self.definite_stores)

    def _cache_scope_reads(self, node: nodes.Node) -> None:
        # Analyze descendants first to avoid recursing through nested frames.
        pending = [node]
        scopes = []
        while pending:
            child = pending.pop()
            if child in self._scope_reads:
                continue
            if isinstance(child, self._scoped_nodes):
                scopes.append(child)
            pending.extend(child.iter_child_nodes())
        for scope in reversed(scopes):
            self._scope_reads[scope] = self._find_scope_reads(scope)

    def _find_scope_reads(self, node: nodes.Node) -> t.Set[str]:
        scope = _ContextSymbols(self)
        if isinstance(node, nodes.OverlayScope):
            # Only the context expression uses the containing frame.
            FrameSymbolVisitor(scope).visit(node.context)
            return scope.early_reads

        if isinstance(node, nodes.For):
            scope.declare_parameter("loop")
            scope.analyze_node(node, for_branch="body")
            reads = scope.early_reads
            for branch in ("test", "else"):
                scope = _ContextSymbols(self)
                scope.analyze_node(node, for_branch=branch)
                reads.update(scope.early_reads)
            return reads

        scope.analyze_node(node)
        if isinstance(node, nodes.AssignBlock) and node.filter is not None:
            FrameSymbolVisitor(scope).visit(node.filter)
        if isinstance(node, (nodes.Macro, nodes.CallBlock)):
            scope.early_reads.difference_update(
                find_undeclared(node.body, ("caller", "kwargs", "varargs"))
            )
        return scope.early_reads


class TrackingCodeGenerator(CodeGenerator):
    """We abuse the code generator for introspection."""

    symbols_class = _ContextSymbols

    def __init__(self, environment: "Environment") -> None:
        super().__init__(environment, "<introspection>", "<introspection>")
        self.undeclared_identifiers: t.Set[str] = set()

    def write(self, x: str) -> None:
        """Don't write."""

    def enter_frame(self, frame: Frame) -> None:
        """Remember all undeclared identifiers."""
        super().enter_frame(frame)

        symbols = t.cast(_ContextSymbols, frame.symbols)
        local_fallbacks = symbols.exhaustive_stores - symbols.early_reads
        for action, param in symbols.loads.values():
            if (
                action == VAR_LOAD_RESOLVE
                and param not in self.environment.globals
                and param not in local_fallbacks
            ):
                self.undeclared_identifiers.add(param)


def find_undeclared_variables(ast: nodes.Template) -> t.Set[str]:
    """Returns the variables in the AST that may need a value from the
    context at runtime.  Because at compile time it's not known which
    variables will be used depending on the path the execution takes at
    runtime, all variables are returned.

    >>> from jinja2 import Environment, meta
    >>> env = Environment()
    >>> ast = env.parse('{% set foo = 42 %}{{ bar + foo }}')
    >>> meta.find_undeclared_variables(ast) == {'bar'}
    True

    .. admonition:: Implementation

       Internally the code generator is used for finding undeclared variables.
       This is good to know because the code generator might raise a
       :exc:`TemplateAssertionError` during compilation and as a matter of
       fact this function can currently raise that exception as well.
    """
    codegen = TrackingCodeGenerator(ast.environment)  # type: ignore
    codegen.visit(ast)
    return codegen.undeclared_identifiers


_ref_types = (nodes.Extends, nodes.FromImport, nodes.Import, nodes.Include)
_RefType = t.Union[nodes.Extends, nodes.FromImport, nodes.Import, nodes.Include]


def find_referenced_templates(ast: nodes.Template) -> t.Iterator[t.Optional[str]]:
    """Finds all the referenced templates from the AST.  This will return an
    iterator over all the hardcoded template extensions, inclusions and
    imports.  If dynamic inheritance or inclusion is used, `None` will be
    yielded.

    >>> from jinja2 import Environment, meta
    >>> env = Environment()
    >>> ast = env.parse('{% extends "layout.html" %}{% include helper %}')
    >>> list(meta.find_referenced_templates(ast))
    ['layout.html', None]

    This function is useful for dependency tracking.  For example if you want
    to rebuild parts of the website after a layout template has changed.
    """
    template_name: t.Any

    for node in ast.find_all(_ref_types):
        template: nodes.Expr = node.template  # type: ignore

        if not isinstance(template, nodes.Const):
            # a tuple with some non consts in there
            if isinstance(template, (nodes.Tuple, nodes.List)):
                for template_name in template.items:
                    # something const, only yield the strings and ignore
                    # non-string consts that really just make no sense
                    if isinstance(template_name, nodes.Const):
                        if isinstance(template_name.value, str):
                            yield template_name.value
                    # something dynamic in there
                    else:
                        yield None
            # something dynamic we don't know about here
            else:
                yield None
            continue
        # constant is a basestring, direct template name
        if isinstance(template.value, str):
            yield template.value
        # a tuple or list (latter *should* not happen) made of consts,
        # yield the consts that are strings.  We could warn here for
        # non string values
        elif isinstance(node, nodes.Include) and isinstance(
            template.value, (tuple, list)
        ):
            for template_name in template.value:
                if isinstance(template_name, str):
                    yield template_name
        # something else we don't care about, we could warn here
        else:
            yield None
