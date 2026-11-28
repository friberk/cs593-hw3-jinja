# Jinja

## CS59300 Homework 3

This repository fixes [Pallets issue #2069][issue-2069] in `jinja2.meta`.
An `if` / `elif` / `else` that assigns a name on every path before any use
does not require that name in the external context. The tests also cover
incomplete assignments, nested conditionals, and reads before assignment.

The upstream base is tag `3.1.6`, commit
`15206881c006c79667fe5154fe80c01c65410679`.

### Run the tests

In a clone of this repository, create an environment with Python 3.12.
The commands below use a POSIX shell.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements/tests.txt -e .
.venv/bin/python -m pytest -q tests/test_api.py tests/test_ext.py -k 'undeclared_variables_in_if or if_assignment_can_capture_context_value or overlay_context_read_before_conditional_assignment'
.venv/bin/python -m pytest -q
```

### Reproduce the original failure

Commit `265f70e19215e83ae619879f2cb4141680afabc3` adds the tests while
leaving the release source intact. Create a separate worktree so each
pytest invocation imports the intended checkout.

```sh
git worktree add --detach ../jinja-3.1.6-repro 265f70e19215e83ae619879f2cb4141680afabc3
cd ../jinja-3.1.6-repro
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements/tests.txt -e .
.venv/bin/python -m pytest -q --tb=short 'tests/test_api.py::TestMeta::test_find_undeclared_variables_in_if[issue-2069]'
```

The issue test fails with `{'control', 'output'}` where it expects
`{'control'}`. Running the same test on the patched branch passes.

[issue-2069]: https://github.com/pallets/jinja/issues/2069

## About Jinja

Jinja is a fast, expressive, extensible templating engine. Special
placeholders in the template allow writing code similar to Python
syntax. Then the template is passed data to render the final document.

It includes:

-   Template inheritance and inclusion.
-   Define and import macros within templates.
-   HTML templates can use autoescaping to prevent XSS from untrusted
    user input.
-   A sandboxed environment can safely render untrusted templates.
-   AsyncIO support for generating templates and calling async
    functions.
-   I18N support with Babel.
-   Templates are compiled to optimized Python code just-in-time and
    cached, or can be compiled ahead-of-time.
-   Exceptions point to the correct line in templates to make debugging
    easier.
-   Extensible filters, tests, functions, and even syntax.

Jinja's philosophy is that while application logic belongs in Python if
possible, it shouldn't make the template designer's job difficult by
restricting functionality too much.


## In A Nutshell

```jinja
{% extends "base.html" %}
{% block title %}Members{% endblock %}
{% block content %}
  <ul>
  {% for user in users %}
    <li><a href="{{ user.url }}">{{ user.username }}</a></li>
  {% endfor %}
  </ul>
{% endblock %}
```

## Donate

The Pallets organization develops and supports Jinja and other popular
packages. In order to grow the community of contributors and users, and
allow the maintainers to devote more time to the projects, [please
donate today][].

[please donate today]: https://palletsprojects.com/donate

## Contributing

See our [detailed contributing documentation][contrib] for many ways to
contribute, including reporting issues, requesting features, asking or answering
questions, and making PRs.

[contrib]: https://palletsprojects.com/contributing/
