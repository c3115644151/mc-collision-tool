#!/usr/bin/env python3
"""Report whether a recoloured family is a pure texture swap.

A recolour may change textures and nothing else: same element boxes, same per-face
uv, same per-face rotation. Anything else means the variant drifted from the model it
was supposed to copy, which players see as a broken render rather than another colour.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / 'src/main/resources/assets/pastoral_home/models/block'
TEXTURES = ROOT / 'src/main/resources/assets/pastoral_home/textures'
from PIL import Image

# 'white' and 'black' are also piano key kinds, so colour tokens are only stripped from
# families that are actually dyed; wood families strip wood tokens only.
WOODS = ('dark_oak', 'pale_oak', 'oak', 'spruce', 'birch', 'jungle', 'acacia', 'mangrove',
         'cherry', 'bamboo', 'crimson', 'warped')
DYES = ('light_blue', 'light_gray', 'white', 'orange', 'magenta', 'yellow', 'lime', 'pink',
        'gray', 'cyan', 'purple', 'blue', 'brown', 'green', 'red', 'black')


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding='utf-8'))


def chain(model: dict) -> list:
    """Model plus every parent it inherits from, nearest first."""
    links = [model]
    while links[-1].get('parent'):
        name = links[-1]['parent'].split(':')[-1].split('/')[-1]
        path = ASSETS / f'{name}.json'
        if not path.is_file() or any(link.get('parent', '').endswith(name) for link in links[:-1]):
            break
        links.append(load(path))
    return links


def flatten(model: dict, seen=()) -> list:
    if 'elements' in model:
        return model['elements']
    parent = model.get('parent')
    if not parent:
        return []
    name = parent.split(':')[-1].split('/')[-1]
    if name in seen:
        return []
    return flatten(load(ASSETS / f'{name}.json'), seen + (name,))


def texture_size(links: list, face: dict) -> int:
    """Pixel width of the atlas a face samples. uv is normalised over 16 texels, so the
    same patch written against a 64 px sheet and a 128 px sheet has different numbers."""
    key = (face.get('texture') or '').lstrip('#')
    for link in links:
        reference = link.get('textures', {}).get(key)
        if not isinstance(reference, str) or reference.startswith('#'):
            continue
        path = TEXTURES / (reference.split(':')[-1] + '.png')
        if path.is_file():
            with Image.open(path) as image:
                return image.width
    return 16


def shape(model_name: str) -> list:
    """Boxes plus per-face uv in atlas pixels, and rotation. Texture ids are dropped."""
    model = load(ASSETS / f'{model_name}.json')
    links = chain(model)
    out = []
    for element in flatten(model):
        faces = []
        for face_name in sorted(element.get('faces', {})):
            face = element['faces'][face_name]
            width = texture_size(links, face)
            scale = width / 16.0
            u0, v0, u1, v1 = (float(value) * scale for value in face['uv'])
            faces.append((face_name, (round(u0, 2), round(v0, 2), round(u1, 2), round(v1, 2)),
                          int(face.get('rotation', 0)) % 360, width))
        rotation = element.get('rotation') or {}
        out.append((tuple(float(v) for v in element['from']), tuple(float(v) for v in element['to']),
                    float(rotation.get('angle', 0.0)), tuple(faces)))
    return out


def faces_differ(want: tuple, got: tuple) -> bool:
    """Same patch of the same atlas means the same drawing. A variant painted on a
    differently sized sheet (a hand-drawn 64 px original beside 128 px recolours) may carry
    different numbers as long as it samples a patch of the same pixel size."""
    if len(want) != len(got):
        return True
    by_name = {face[0]: face for face in got}
    for face in want:
        other = by_name.get(face[0])
        if other is None:
            return True
        if face[2] != other[2]:
            return True
        if face[3] == other[3]:
            if face[1] != other[1]:
                return True
            continue
        want_size = (round(abs(face[1][2] - face[1][0]), 2), round(abs(face[1][3] - face[1][1]), 2))
        got_size = (round(abs(other[1][2] - other[1][0]), 2), round(abs(other[1][3] - other[1][1]), 2))
        if want_size != got_size:
            return True
    return False


def split_token(stem: str) -> tuple:
    """Split 'table_<wood>_<part>' / '<part>_<dye>' into (key, token), honouring which
    token list belongs to the family so 'white' stays a key kind on pianos."""
    parts = stem.split('_')
    wood_family = parts[0] in ('piano', 'table')
    vocabulary = WOODS if wood_family else DYES
    if not wood_family:
        pair = '_'.join(parts[-2:])
        if len(parts) > 2 and pair in vocabulary:
            return '_'.join(parts[:-2]), pair
    candidates = [1, len(parts) - 1] if wood_family else [len(parts) - 1]
    for index in candidates:
        pair = '_'.join(parts[index:index + 2])
        if pair in vocabulary:
            return '_'.join(parts[:index] + parts[index + 2:]), pair
        if parts[index] in vocabulary:
            return '_'.join(parts[:index] + parts[index + 1:]), parts[index]
    return stem, ''


def audit(prefixes) -> int:
    models = sorted(path.stem for path in ASSETS.glob('*.json')
                    if any(path.stem.startswith(p) for p in prefixes))
    groups = {}
    for stem in models:
        groups.setdefault(split_token(stem)[0], []).append(stem)
    broken = 0
    for key, members in sorted(groups.items()):
        if len(members) < 2:
            continue
        reference = key if key in members else members[0]
        shapes = {member: shape(member) for member in members}
        want = shapes[reference]
        offenders = []
        for member in members:
            if member == reference:
                continue
            got = shapes[member]
            if len(got) != len(want):
                offenders.append(f'{member}: {len(got)} elements vs {len(want)}')
                continue
            for index, (a, b) in enumerate(zip(want, got)):
                if a[:3] != b[:3]:
                    offenders.append(f'{member}: element {index} box/rotation {b[:3]} vs {a[:3]}')
                    break
                if faces_differ(a[3], b[3]):
                    want_faces = {face[0]: face for face in a[3]}
                    got_faces = {face[0]: face for face in b[3]}
                    differing = [name for name in want_faces
                                 if name not in got_faces or want_faces[name] != got_faces[name]]
                    offenders.append(f'{member}: element {index} faces differ {differing[:3]} '
                                     f'got {[got_faces.get(n) for n in differing[:1]]} want '
                                     f'{[want_faces.get(n) for n in differing[:1]]}')
                    break
        print(f'{"ok  " if not offenders else "FAIL"} {key:32s} {len(members):2d} variants  ref={reference}')
        for line in offenders[:4]:
            print(f'       {line}')
        broken += bool(offenders)
    return broken


if __name__ == '__main__':
    prefixes = sys.argv[1:] or ['sofa_', 'bed_', 'table_', 'piano_']
    total = audit(prefixes)
    print(f'families with drift: {total}')
    raise SystemExit(1 if total else 0)
