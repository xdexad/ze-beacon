"""Draws docs/images/garland.svg: fifteen simulated Beacons, the colours come from the firmware's own code.

python tools/picture.py [scene] > docs/images/garland.svg"""

from __future__ import annotations

import sys

from ze_beacon.sim import SimBoard, screen_rgb, sim_serial

COUNT, SECONDS, STEP = 15, 12, 125  # boards, length of the loop, ms between two pictures
W, H = 960, 250


def colors(scene: str) -> list[list[tuple[str, str]]]:
    out = []
    for i in range(COUNT):
        b = SimBoard(sim_serial(i + 1), host=False)
        b.run(6000)
        b.ask(f"scene {scene}")
        b.run(4000 + 777 * i)
        frames = []
        for _ in range(SECONDS * 1000 // STEP):
            b.run(STEP)
            light = b.light()
            frames.append(tuple("#{:02x}{:02x}{:02x}".format(*screen_rgb(light[k : k + 3])) for k in (0, 3)))
        out.append(frames)
    return out


def animated(shape: str, values: list[str]) -> str:
    short = [v for v in values]
    return f'<{shape} fill="{short[0]}"><animate attributeName="fill" dur="{SECONDS}s" repeatCount="indefinite" values="{";".join([*short, short[0]])}"/></{shape.split()[0]}>'


def main() -> None:
    scene = sys.argv[1] if len(sys.argv) > 1 else "garland"
    print(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="Fifteen Beacons, scene {scene}">'
    )
    print(
        '<defs><filter id="g" x="-150%" y="-150%" width="400%" height="400%"><feGaussianBlur stdDeviation="13"/></filter>'
    )
    print(
        '<linearGradient id="n" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#0b0d14"/><stop offset="1" stop-color="#15131a"/></linearGradient></defs>'
    )
    print(f'<rect width="{W}" height="{H}" rx="10" fill="url(#n)"/>')
    pitch = (W - 60) / COUNT
    for i, frames in enumerate(colors(scene)):
        x = 30 + pitch * (i + 0.5)
        y = 92 + 9 * ((i * 7) % 5 - 2)
        tip, side = [f[0] for f in frames], [f[1] for f in frames]
        print(f'<g transform="translate({x:.0f} {y})">')
        print('<g filter="url(#g)" opacity=".75">')
        print(animated('ellipse cy="-6" rx="23" ry="20"', tip))
        print(animated('ellipse cy="44" rx="20" ry="28"', side) + "</g>")
        print('<path d="M-6 88h12v20h-12z" fill="#8b8f98"/><path d="M-11 78h22v12h-22z" fill="#23252d"/>')
        print(animated('path d="M-11 16h22v62h-22z"', side))
        print(animated('path d="M-11 16v-20a11 11 0 0 1 22 0v20z"', tip))
        print('<path d="M-11 78v-82a11 11 0 0 1 22 0v82z" fill="none" stroke="#fff" stroke-opacity=".18"/></g>')
    print("</svg>")


if __name__ == "__main__":
    main()
