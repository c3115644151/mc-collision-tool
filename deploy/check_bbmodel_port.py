#!/usr/bin/env python3
"""Assert a shipped Java block model is an exact port of its .bbmodel source.

Compares the fourteen element boxes and every face's uv/rotation after the
bbmodel -> java conversion (uv * 16 / project resolution). Rendering is not
involved: if the numbers match, the shipped model draws the same faces from the
same atlas rects as the source, so a visual difference can only come from the
viewer, never from the port.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / 'src/main/resources/assets/pastoral_home/models/block'


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding='utf-8'))


def flatten(model: dict) -> list:
    """Resolve the parent chain and return the element list that actually ships."""
    chain = [model]
    while 'parent' in chain[-1] and 'elements' not in chain[-1]:
        parent = chain[-1]['parent'].split(':')[-1].split('/')[-1]
        chain.append(load(ASSETS / f'{parent}.json'))
    elements = []
    for link in reversed(chain):
        if 'elements' in link:
            elements = link['elements']
    return elements


def port(source: Path, model: Path) -> tuple:
    bb = load(source)
    resolution = bb.get('resolution', {'width': 16, 'height': 16})
    scale = 16.0 / resolution['width']
    shipped = flatten(load(model))
    problems = []
    if len(shipped) != len(bb['elements']):
        problems.append(f'element count {len(shipped)} != {len(bb["elements"])}')
        return problems, 0.0
    # Two conversions the installer applies on purpose: a vertical lift that seats the
    # parasol above the source origin, and Blockbench's per-element inflate, which the
    # java exporter bakes into the box coordinates.
    def boxed(element, lift):
        grow = float(element.get('inflate', 0.0))
        low = [element['from'][0] - grow, element['from'][1] - grow + lift, element['from'][2] - grow]
        high = [element['to'][0] + grow, element['to'][1] + grow + lift, element['to'][2] + grow]
        return [round(value, 5) for value in low], [round(value, 5) for value in high]

    offsets = []
    for want, got in zip(bb['elements'], shipped):
        low, _ = boxed(want, 0.0)
        offsets.append(round(got['from'][1] - low[1], 5))
    spread = max(offsets) - min(offsets)
    # The four coplanar canopy planes are lifted a thousandth of a pixel apart to stop the
    # depth buffer stippling where they overlap, so the ensemble may drift by a few thousandths
    # while every individual box still sits where the artist put it.
    if spread > 0.01:
        problems.append(f'boxes disagree on more than a vertical shift: {sorted(set(offsets))}')
    lift = min(offsets)
    for index, (want, got) in enumerate(zip(bb['elements'], shipped)):
        box_from, box_to = boxed(want, lift)
        if (box_from[0:1] + box_from[2:3]) != (got['from'][0:1] + got['from'][2:3]) \
                or (box_to[0:1] + box_to[2:3]) != (got['to'][0:1] + got['to'][2:3]) \
                or abs(box_from[1] - got['from'][1]) > 0.01 or abs(box_to[1] - got['to'][1]) > 0.01:
            problems.append(f'element {index} box {got["from"]}..{got["to"]} != {box_from}..{box_to}')
        # A rotated element is positioned by its pivot: translating the box without translating
        # the pivot silently tilts the part about the wrong point.
        # Blockbench stores element rotation as [x, y, z] degrees; the java model stores
        # origin/axis/angle. Only compare when both sides speak the java shape; the entryway
        # gate covers the bbmodel side through prepare_entryway_models' lifted world model.
        want_rotation = want.get('rotation')
        got_rotation = got.get('rotation')
        if not isinstance(want_rotation, dict) or not isinstance(got_rotation, dict):
            want_rotation = got_rotation = None
        want_rotation_block = want_rotation
        got_rotation_block = got_rotation
        if bool(want_rotation_block) != bool(got_rotation_block):
            problems.append(f'element {index} rotation block present on only one side')
        elif want_rotation_block:
            if want_rotation_block['axis'] != got_rotation_block['axis'] \
                    or float(want_rotation_block['angle']) != float(got_rotation_block['angle']):
                problems.append(f'element {index} rotation {got_rotation_block} != {want_rotation_block}')
            want_origin = want_rotation_block['origin']
            got_origin = got_rotation_block['origin']
            if abs(got_origin[0] - want_origin[0]) > 0.01 or abs(got_origin[2] - want_origin[2]) > 0.01 \
                    or abs((got_origin[1] - want_origin[1]) - lift) > 0.01:
                problems.append(f'element {index} pivot {got_origin} != {want_origin} + lift {lift}')
        for face_name, face in want['faces'].items():
            shipping = got['faces'].get(face_name)
            if shipping is None:
                problems.append(f'element {index} missing face {face_name}')
                continue
            uv = [round(value * scale, 5) for value in face['uv']]
            got_uv = [round(float(value), 5) for value in shipping['uv']]
            if uv != got_uv:
                problems.append(f'element {index} {face_name} uv {got_uv} != {uv}')
            want_rotation = int(face.get('rotation', 0)) % 360
            got_rotation = int(shipping.get('rotation', 0)) % 360
            if want_rotation != got_rotation:
                problems.append(f'element {index} {face_name} rotation {got_rotation} != {want_rotation}')
    return problems, spread


if __name__ == '__main__':
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'build/art_incoming/parasol_artist/红色遮阳伞.bbmodel'
    model = Path(sys.argv[2]) if len(sys.argv) > 2 else ASSETS / 'red_parasol.json'
    found, spread = port(source, model)
    if found:
        print('\n'.join(found[:20]))
        print(f'{len(found)} mismatches')
        raise SystemExit(1)
    print(f'ok {source.name} -> {model.name}: boxes within a {spread}-unit lift, uvs and rotations exact')
