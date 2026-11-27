"""Métrica de acoplamento (Main Sequence) por componente, com a régua fixa do requisito 3.

Uso:
    python metrics/coupling.py <pasta app/helpdesk de qualquer checkout> <nome>

Grava metrics/results/<nome>.csv (cabeçalho exato `component,ca,ce,i,a,d`) e
metrics/results/<nome>.svg (gráfico A x I com a Main Sequence traçada).
Só usa a biblioteca padrão, para que qualquer pessoa reproduza a medição.

A régua:
- componente: cada módulo .py da pasta, incluindo subpastas, identificado pelo caminho
  com pontos (ex.: adapters.gateway), exceto os __init__.py;
- dependência: um import, relativo ou absoluto, que resolve para outro componente;
  bibliotecas externas e da biblioteca padrão não contam;
- Ca: quantos componentes importam este; Ce: quantos este importa;
- I = Ce / (Ce + Ca), ou 0 quando os dois são zero;
- A = classes abstratas (que herdam de typing.Protocol ou abc.ABC) / total de classes,
  ou 0 quando o módulo não tem classes;
- D = |A + I - 1|; valores arredondados para 2 casas.
"""

import argparse
import ast
import csv
import pathlib
import sys

RESULTS = pathlib.Path(__file__).resolve().parent / "results"
ABSTRACT_BASES = {"Protocol", "typing.Protocol", "ABC", "abc.ABC"}


def discover(root: pathlib.Path) -> dict[str, pathlib.Path]:
    """Mapeia nome do componente (caminho com pontos) -> arquivo."""
    components = {}
    for path in sorted(root.rglob("*.py")):
        if path.name == "__init__.py":
            continue
        relative = path.relative_to(root).with_suffix("")
        components[".".join(relative.parts)] = path
    return components


def inside_package(dotted: str, package: str) -> str | None:
    """Para um import absoluto, o caminho relativo à raiz medida; None se for de fora (externo)."""
    if dotted == package:
        return ""
    if dotted.startswith(package + "."):
        return dotted[len(package) + 1:]
    return None


def join(*parts: str) -> str:
    return ".".join(p for p in parts if p)


def dependencies(name: str, path: pathlib.Path, root: pathlib.Path, components: set[str]) -> set[str]:
    """Componentes que este arquivo importa (cada import resolvido para um componente)."""
    package = root.name  # nome do pacote, ex.: helpdesk
    here = list(path.relative_to(root).parent.parts)  # subpasta do arquivo dentro do pacote
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()

    def add(candidates: list[str]) -> None:
        # o primeiro candidato que é um componente vence (submódulo antes do módulo)
        for candidate in candidates:
            if candidate in components:
                found.add(candidate)
                return

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                relative = inside_package(alias.name, package)
                if relative is not None:
                    add([relative])
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # import relativo: sobe (level - 1) pastas a partir da do arquivo
                up = node.level - 1
                if up > len(here):
                    continue
                base = join(*here[: len(here) - up], node.module or "")
            else:
                base = inside_package(node.module or "", package)
                if base is None:
                    continue  # biblioteca externa ou padrão
            for alias in node.names:
                add([join(base, alias.name), base])
    found.discard(name)
    return found


def base_name(node: ast.expr) -> str:
    if isinstance(node, ast.Subscript):  # Protocol[T]
        node = node.value
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{base_name(node.value)}.{node.attr}"
    return ""


def abstractness(path: pathlib.Path) -> float:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
    if not classes:
        return 0.0
    abstract = [c for c in classes if any(base_name(b) in ABSTRACT_BASES for b in c.bases)]
    return len(abstract) / len(classes)


def measure(root: pathlib.Path) -> list[dict]:
    components = discover(root)
    names = set(components)
    efferent = {n: dependencies(n, p, root, names) for n, p in components.items()}
    afferent = {n: {m for m, deps in efferent.items() if n in deps} for n in components}
    rows = []
    for name in sorted(components):
        ca, ce = len(afferent[name]), len(efferent[name])
        i = ce / (ce + ca) if ce + ca else 0.0
        a = abstractness(components[name])
        d = abs(a + i - 1)
        rows.append({"component": name, "ca": ca, "ce": ce, "i": round(i, 2), "a": round(a, 2), "d": round(d, 2)})
    return rows


def write_csv(rows: list[dict], path: pathlib.Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(["component", "ca", "ce", "i", "a", "d"])
        for r in rows:
            writer.writerow([r["component"], r["ca"], r["ce"], f"{r['i']:.2f}", f"{r['a']:.2f}", f"{r['d']:.2f}"])


def in_pain_zone(r: dict) -> bool:
    return r["a"] < 0.5 and r["i"] < 0.5 and r["d"] >= 0.5


def write_svg(rows: list[dict], title: str, path: pathlib.Path) -> None:
    size, margin = 520, 70
    plot = size - 2 * margin

    def x(i: float) -> float:
        return margin + i * plot

    def y(a: float) -> float:
        return size - margin - a * plot

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size + 260}" height="{size}" '
        f'font-family="Helvetica, Arial, sans-serif" font-size="12">',
        f'<rect width="100%" height="100%" fill="white"/>',
        f'<text x="{margin}" y="30" font-size="16" font-weight="bold">Main Sequence: {title}</text>',
        # zonas
        f'<polygon points="{x(0)},{y(0)} {x(0.5)},{y(0)} {x(0)},{y(0.5)}" fill="#f8d7da"/>',
        f'<text x="{x(0.02)}" y="{y(0.04)}" fill="#842029">zona de dor</text>',
        f'<polygon points="{x(1)},{y(1)} {x(0.5)},{y(1)} {x(1)},{y(0.5)}" fill="#e2e3e5"/>',
        f'<text x="{x(0.72)}" y="{y(0.95)}" fill="#41464b">zona de inutilidade</text>',
        f'<rect x="{x(0)}" y="{y(1)}" width="{plot}" height="{plot}" fill="none" stroke="#333"/>',
        f'<line x1="{x(0)}" y1="{y(1)}" x2="{x(1)}" y2="{y(0)}" stroke="#0d6efd" stroke-width="2" stroke-dasharray="6,4"/>',
        f'<text x="{x(0.55)}" y="{y(0.5) - 6}" fill="#0d6efd" transform="rotate(45 {x(0.55)} {y(0.5) - 6})">'
        f'Main Sequence (A + I = 1)</text>',
        f'<text x="{x(0.5)}" y="{size - 30}" text-anchor="middle">Instabilidade I = Ce / (Ce + Ca)</text>',
        f'<text x="20" y="{y(0.5)}" text-anchor="middle" transform="rotate(-90 20 {y(0.5)})">Abstração A</text>',
    ]
    for tick in (0, 0.25, 0.5, 0.75, 1):
        parts.append(f'<text x="{x(tick)}" y="{size - margin + 16}" text-anchor="middle">{tick:g}</text>')
        parts.append(f'<text x="{margin - 8}" y="{y(tick) + 4}" text-anchor="end">{tick:g}</text>')
    # pontos (componentes no mesmo lugar são agrupados num número)
    groups: dict[tuple, list[str]] = {}
    for r in rows:
        groups.setdefault((r["i"], r["a"]), []).append(r["component"])
    for index, ((i, a), names) in enumerate(sorted(groups.items())):
        color = "#dc3545" if a < 0.5 and i < 0.5 and abs(a + i - 1) >= 0.5 else "#198754"
        parts.append(f'<circle cx="{x(i)}" cy="{y(a)}" r="6" fill="{color}" stroke="black" stroke-width="0.5"/>')
        parts.append(f'<text x="{x(i) + 9}" y="{y(a) - 7}" font-weight="bold">{index + 1}</text>')
        groups[(i, a)] = [f"{index + 1}"] + names
    legend_x, legend_y = size + 10, 60
    parts.append(f'<text x="{legend_x}" y="{legend_y}" font-weight="bold">componente (I, A, D)</text>')
    line = legend_y + 18
    for (i, a), (label, *names) in sorted(groups.items(), key=lambda kv: int(kv[1][0])):
        for n in names:
            d = next(r["d"] for r in rows if r["component"] == n)
            parts.append(f'<text x="{legend_x}" y="{line}">{label}. {n} ({i:.2f}, {a:.2f}, {d:.2f})</text>')
            line += 16
    parts.append(f'<text x="{legend_x}" y="{line + 10}" fill="#dc3545">vermelho: zona de dor</text>')
    parts.append(f'<text x="{legend_x}" y="{line + 26}" fill="#555">(A &lt; 0,5, I &lt; 0,5 e D ≥ 0,5)</text>')
    parts.append("</svg>")
    path.write_text("\n".join(parts) + "\n", encoding="utf-8", newline="\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", type=pathlib.Path, help="pasta app/helpdesk a medir")
    parser.add_argument("name", help="nome da medição (ex.: v1-coupled)")
    args = parser.parse_args()
    root = args.source.resolve()
    if not root.is_dir():
        sys.exit(f"pasta não encontrada: {root}")
    rows = measure(root)
    RESULTS.mkdir(exist_ok=True)
    write_csv(rows, RESULTS / f"{args.name}.csv")
    write_svg(rows, args.name, RESULTS / f"{args.name}.svg")
    print(f"component,ca,ce,i,a,d  ->  metrics/results/{args.name}.csv / .svg")
    for r in rows:
        flag = "  <- zona de dor" if in_pain_zone(r) else ""
        print(f"{r['component']},{r['ca']},{r['ce']},{r['i']:.2f},{r['a']:.2f},{r['d']:.2f}{flag}")


if __name__ == "__main__":
    main()
