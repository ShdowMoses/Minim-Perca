import json
import subprocess
import tempfile
import sys
from pathlib import Path


POLYGONS = [
    [(0, 0), (320, 0), (320, 500), (0, 500)],
    [(0, 0), (320, 0), (260, 420), (60, 420)],
    [(0, 0), (360, 0), (360, 140), (160, 140), (160, 400), (0, 400)],
    [(0, 0), (300, 0), (150, 480)],
    [(0, 0), (400, 0), (400, 400), (300, 400),
    (300, 150), (100, 150), (100, 400), (0, 400)],
    [(80, 0), (300, 50), (350, 250), (250, 450), (50, 400), (0, 200)],
    [(0, 0), (450, 0), (400, 200), (300, 350), (0, 300)],
    [(150, 0), (300, 100), (250, 400), (50, 400), (0, 100)],
    [(0, 0), (400, 0), (400, 150), (250, 150),
    (250, 450), (150, 450), (150, 150), (0, 150)],
    [(0, 0), (250, 0), (350, 300), (100, 350)],
]


def closed_ring(points: list[tuple[int, int]]) -> list[list[int]]:
    coordinates = [list(point) for point in points]
    return coordinates + [coordinates[0]]


def make_instance() -> dict:
    return {
        "name": "minimperca_smoke",
        "strip_height": 1500.0,
        "min_item_separation": 2.0,
        "items": [
            {
                "id": item_id,
                "demand": 1,
                "orientation": {
                    "rotation": {
                        "mode": "discrete",
                        "angles": [0, 180],
                    }
                },
                "shape": {
                    "type": "simple_polygon",
                    "data": closed_ring(polygon),
                },
            }
            for item_id, polygon in enumerate(POLYGONS)
        ],
    }


def main() -> None:
    if len(POLYGONS) != 10:
        raise SystemExit("Fixture harus berisi tepat 10 poligon.")

    work_dir = Path(tempfile.gettempdir()) / "minim-perca-sparrow-smoke"
    output_dir = work_dir / "output"
    output_dir.mkdir(parents=True, exist_ok=True)

    # Buat folder input dan output jika belum ada.
    output_dir.mkdir(parents=True, exist_ok=True)

    input_path = work_dir / "input.json"
    input_path.write_text(
        json.dumps(make_instance(), indent=2),
        encoding="utf-8",
    )

    host_path = str(work_dir.resolve()).replace("\\", "/")
    mount = f"type=bind,source={host_path},target=/work"

    result = subprocess.run(
        [
            "docker", "run", "--rm",
            "--mount", mount,
            "minim-perca-sparrow:0.3.0",
            "-i", "/work/input.json",
            "-t", "10",
            "-s", "42",
            "--workers", "1",
        ],
        capture_output=True,
        text=True,
        timeout=180,
    )

    print(result.stdout, end="")
    if result.returncode != 0:
        print(result.stderr, file=sys.stderr)
        raise SystemExit(result.returncode)

    svg_path = output_dir / "final_minimperca_smoke.svg"
    json_path = output_dir / "final_minimperca_smoke.json"

    for path in (svg_path, json_path):
        if not path.is_file() or path.stat().st_size == 0:
            raise SystemExit(f"Output Sparrow tidak ditemukan: {path}")

    solution = json.loads(json_path.read_text(encoding="utf-8"))
    placed_ids = sorted(
        item["item_id"]
        for item in solution["solution"]["layout"]["placed_items"]
    )
    expected_ids = list(range(len(POLYGONS)))

    if placed_ids != expected_ids:
        raise SystemExit(
            f"Jumlah item di solusi salah: {placed_ids}; "
            f"seharusnya {expected_ids}"
        )

    print(f"SVG tersimpan: {svg_path}")
    print(f"JSON tersimpan: {json_path}")
    print("PASS: Sparrow menempatkan 10/10 item.")
    

if __name__ == "__main__":
    main()