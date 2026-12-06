# SPDX-License-Identifier: GPL-2.0-or-later
"""Named anatomical contact discovery from the S3O/GLB structural reader."""
import re


def left_contacts(pieces):
    """Use named support subtrees, retaining every leg rather than one per bot.

    Distal toes/heels belong to their foot. Terminal legs are the fallback for
    models without separate feet. Ground-contact hands cover quadruped Fido.
    Anatomical labels take precedence over the engine's model-X reflection.
    """
    rows = []

    def visit(piece, ancestors):
        rows.append((piece, ancestors))
        for child in piece.get('children', []):
            visit(child, ancestors + [piece])

    for piece in pieces:
        visit(piece, [])
    names = [piece['name'] for piece, _ in rows]
    if len(set(names)) != len(names):
        raise ValueError('Duplicate piece names require an explicit contact selection')

    def left(name):
        return bool(re.search(r'(?:[_.-]l|[_.-]left)$', name, re.I)
                    or re.match(r'^(?:lfoot|leftfoot|lleg|lefthand)', name, re.I))

    def support(piece):
        return left(piece['name']) and bool(re.search(r'foot|tarsus|hand', piece['name'], re.I))

    selected = [(piece, parents) for piece, parents in rows if support(piece)
                and not any(support(parent) for parent in parents)]
    for piece, parents in rows:
        if not left(piece['name']) or not re.search(r'leg|shin', piece['name'], re.I):
            continue
        descendants = [p for p, ancestors in rows if piece in ancestors]
        if not any(support(p) or (left(p['name']) and re.search(r'leg|shin', p['name'], re.I))
                   for p in descendants) and not any(support(p) for p in parents):
            selected.append((piece, parents))
    result = []
    for piece, _ in selected:
        meshes = [p['name'] for p, parents in rows
                  if (p is piece or piece in parents) and p.get('vertices', 0)]
        if meshes:
            name = piece['name']
            right = re.sub(r'([_.-])l$', r'\1R', name, flags=re.I)
            if right == name:
                right = re.sub(r'left|^l(?=foot|leg)', lambda m: 'right' if len(m[0]) > 1 else 'r', name, flags=re.I)
            right = next((p for p in names if p.casefold() == right.casefold()), None)
            if right is None:
                raise ValueError(f'{name}: cannot identify the symmetric right contact')
            result.append({'piece': name, 'meshes': meshes, 'right_piece': right,
                           'selection': 'named support subtree' if support(piece) else 'terminal leg subtree'})
    return sorted(result, key=lambda row: row['piece'].casefold())

