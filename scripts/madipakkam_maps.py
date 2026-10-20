import os
import re
import time
import math
import zipfile
from pathlib import Path

import matplotlib.pyplot as plt
import osmnx as ox
from shapely.geometry import box


# ============================================================
# SETTINGS
# ============================================================

OUTPUT_DIR = Path("Green_Madipakkam_OSM_Survey")
ZIP_FILE = Path("Green_Madipakkam_OSM_Survey.zip")

# Overall area downloaded around each locality centre
DOWNLOAD_RADIUS = 900       # metres

# Each A/B/C/D tile shows roughly half of this area.
# Reduce DOWNLOAD_RADIUS to 700 if you want even larger labels.

DPI = 300

# Street-name size
LABEL_SIZE = 8

# Major-road names can be slightly larger
MAJOR_LABEL_SIZE = 9

# OSM network type
NETWORK_TYPE = "drive"


# ============================================================
# 30 PLANTATION AREAS
# ============================================================

AREAS = [
    ("M01", "Madipakkam Core", "Madipakkam, Chennai, Tamil Nadu, India"),
    ("M02", "Karthikeyapuram", "Karthikeyapuram, Madipakkam, Chennai, India"),
    ("M03", "Balaiyah Garden", "Balaiyah Garden, Madipakkam, Chennai, India"),
    ("M04", "Deivanai Nagar", "Deivanai Nagar, Madipakkam, Chennai, India"),
    ("M05", "Ponniamman Nagar", "Ponniamman Nagar, Madipakkam, Chennai, India"),
    ("M06", "Rajalakshmi Nagar", "Rajalakshmi Nagar, Madipakkam, Chennai, India"),
    ("M07", "Ram Nagar", "Ram Nagar, Madipakkam, Chennai, India"),
    ("M08", "Ram Nagar South", "Ram Nagar South, Madipakkam, Chennai, India"),
    ("M09", "Ram Nagar North Extension",
     "Ram Nagar North Extension, Madipakkam, Chennai, India"),
    ("M10", "Sadasiva Nagar", "Sadasiva Nagar, Madipakkam, Chennai, India"),
    ("M11", "Kuberan Nagar", "Kuberan Nagar, Madipakkam, Chennai, India"),
    ("M12", "Kuberan Nagar Extension",
     "Kuberan Nagar Extension, Madipakkam, Chennai, India"),
    ("M13", "New Kuberan Nagar",
     "New Kuberan Nagar, Madipakkam, Chennai, India"),
    ("M14", "LIC Nagar", "LIC Nagar, Madipakkam, Chennai, India"),
    ("M15", "Sri Nagar", "Sri Nagar, Madipakkam, Chennai, India"),
    ("M16", "West Anna Nagar", "West Anna Nagar, Madipakkam, Chennai, India"),
    ("M17", "Rajaji Nagar", "Rajaji Nagar, Madipakkam, Chennai, India"),
    ("M18", "Periyar Nagar", "Periyar Nagar, Madipakkam, Chennai, India"),
    ("M19", "Mylai Balaji Nagar",
     "Mylai Balaji Nagar, Madipakkam, Chennai, India"),
    ("M20", "Madura Kali Nagar",
     "Madura Kali Nagar, Madipakkam, Chennai, India"),
    ("M21", "Meenakshi Nagar",
     "Meenakshi Nagar, Madipakkam, Chennai, India"),
    ("M22", "Sakthi Nagar",
     "Sakthi Nagar, Madipakkam, Chennai, India"),
    ("M23", "Senthil Nagar",
     "Senthil Nagar, Madipakkam, Chennai, India"),
    ("M24", "St Thomas Nagar",
     "St Thomas Nagar, Madipakkam, Chennai, India"),
    ("M25", "VGP Rajesh Nagar",
     "VGP Rajesh Nagar, Madipakkam, Chennai, India"),
    ("M26", "Thai Nagar",
     "Thai Nagar, Madipakkam, Chennai, India"),
    ("M27", "Dr Ramamoorthy Nagar",
     "Dr Ramamoorthy Nagar, Madipakkam, Chennai, India"),
    ("M28", "Ayyappa Nagar",
     "Ayyappa Nagar, Madipakkam, Chennai, India"),
    ("M29", "Ragava Nagar",
     "Ragava Nagar, Madipakkam, Chennai, India"),
    ("M30", "Vanuvampet",
     "Vanuvampet, Chennai, Tamil Nadu, India"),
]


# ============================================================
# HELPERS
# ============================================================

def safe_filename(text):
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")


def normalize_name(name):

    if name is None:
        return None

    if isinstance(name, list):
        name = " / ".join(str(x) for x in name)

    name = str(name).strip()

    if not name or name.lower() == "nan":
        return None

    return name


def angle_for_line(line):
    """
    Calculate approximate angle of street for rotating its label.
    """

    try:
        midpoint = line.interpolate(0.5, normalized=True)

        p1 = line.interpolate(0.45, normalized=True)
        p2 = line.interpolate(0.55, normalized=True)

        dx = p2.x - p1.x
        dy = p2.y - p1.y

        angle = math.degrees(math.atan2(dy, dx))

        # Prevent upside-down labels
        if angle > 90:
            angle -= 180

        if angle < -90:
            angle += 180

        return midpoint, angle

    except Exception:
        return None, 0


# ============================================================
# LABEL STREETS
# ============================================================

def add_street_labels(ax, edges, tile_bounds):

    minx, miny, maxx, maxy = tile_bounds

    labelled = set()

    # Longer streets first
    edges = edges.copy()

    edges["geom_length"] = edges.geometry.length

    edges = edges.sort_values(
        "geom_length",
        ascending=False
    )

    for _, edge in edges.iterrows():

        name = normalize_name(edge.get("name"))

        if not name:
            continue

        geometry = edge.geometry

        if geometry is None:
            continue

        midpoint, angle = angle_for_line(geometry)

        if midpoint is None:
            continue

        # Only labels whose midpoint belongs to this tile
        if not (
            minx <= midpoint.x <= maxx
            and
            miny <= midpoint.y <= maxy
        ):
            continue

        # Avoid printing identical street repeatedly
        key = name.lower()

        if key in labelled:
            continue

        highway = edge.get("highway")

        if isinstance(highway, list):
            highway = highway[0]

        major = highway in [
            "primary",
            "secondary",
            "tertiary",
            "primary_link",
            "secondary_link",
            "tertiary_link",
        ]

        fontsize = (
            MAJOR_LABEL_SIZE
            if major
            else LABEL_SIZE
        )

        ax.text(
            midpoint.x,
            midpoint.y,
            name,
            fontsize=fontsize,
            rotation=angle,
            rotation_mode="anchor",
            ha="center",
            va="center",
            zorder=10,

            # White background makes labels readable
            bbox=dict(
                boxstyle="round,pad=0.12",
                facecolor="white",
                edgecolor="none",
                alpha=0.82,
            ),
        )

        labelled.add(key)


# ============================================================
# DRAW ONE TILE
# ============================================================

def draw_tile(
    edges,
    code,
    locality,
    tile_code,
    tile_name,
    bounds,
):

    minx, miny, maxx, maxy = bounds

    fig, ax = plt.subplots(
        figsize=(11.7, 8.3)
    )

    # -----------------------------------------
    # Roads
    # -----------------------------------------

    for _, edge in edges.iterrows():

        geom = edge.geometry

        if geom is None:
            continue

        highway = edge.get("highway")

        if isinstance(highway, list):
            highway = highway[0]

        if highway in [
            "primary",
            "secondary",
            "tertiary",
        ]:
            width = 1.6

        else:
            width = 0.8

        try:

            x, y = geom.xy

            ax.plot(
                x,
                y,
                linewidth=width,
                zorder=2,
            )

        except Exception:
            pass

    # -----------------------------------------
    # Street labels
    # -----------------------------------------

    add_street_labels(
        ax,
        edges,
        bounds
    )

    # -----------------------------------------
    # Tile extent
    # -----------------------------------------

    ax.set_xlim(minx, maxx)
    ax.set_ylim(miny, maxy)

    ax.set_aspect("equal")

    ax.axis("off")

    # -----------------------------------------
    # Header
    # -----------------------------------------

    ax.set_title(
        f"{code}-{tile_code}  {locality}\n"
        f"{tile_name} Street Survey",
        fontsize=17,
        fontweight="bold",
        pad=14,
    )

    fig.text(
        0.5,
        0.018,
        "GREEN MADIPAKKAM • Street-by-Street Sapling Plantation Survey",
        ha="center",
        fontsize=9,
        weight="bold",
    )

    fig.text(
        0.5,
        0.006,
        "Map data © OpenStreetMap contributors",
        ha="center",
        fontsize=7,
    )

    filename = (
        f"{code}_{tile_code}_"
        f"{safe_filename(locality)}.png"
    )

    filepath = OUTPUT_DIR / filename

    plt.savefig(
        filepath,
        dpi=DPI,
        bbox_inches="tight",
        pad_inches=0.15,
    )

    plt.close(fig)

    print("    Saved:", filename)


# ============================================================
# PROCESS LOCALITY
# ============================================================

def process_locality(code, locality, query):

    print()
    print("=" * 70)
    print(code, locality)
    print("=" * 70)

    print("Geocoding...")

    lat, lon = ox.geocode(query)

    print(
        f"Centre: {lat:.6f}, {lon:.6f}"
    )

    # Chennai safety check
    if not (
        12.85 <= lat <= 13.05
        and
        80.10 <= lon <= 80.30
    ):
        raise RuntimeError(
            "Geocoder returned location outside "
            "the expected Madipakkam/Chennai area."
        )

    print("Downloading OSM roads...")

    graph = ox.graph_from_point(
        (lat, lon),
        dist=DOWNLOAD_RADIUS,
        network_type=NETWORK_TYPE,
        simplify=True,
    )

    # Project into metres.
    graph = ox.project_graph(graph)

    nodes, edges = ox.graph_to_gdfs(
        graph,
        nodes=True,
        edges=True
    )

    minx = nodes.geometry.x.min()
    maxx = nodes.geometry.x.max()

    miny = nodes.geometry.y.min()
    maxy = nodes.geometry.y.max()

    midx = (minx + maxx) / 2
    midy = (miny + maxy) / 2

    # -----------------------------------------
    # Four survey quadrants
    # -----------------------------------------

    tiles = [

        (
            "A",
            "North-West",
            (
                minx,
                midy,
                midx,
                maxy,
            ),
        ),

        (
            "B",
            "North-East",
            (
                midx,
                midy,
                maxx,
                maxy,
            ),
        ),

        (
            "C",
            "South-West",
            (
                minx,
                miny,
                midx,
                midy,
            ),
        ),

        (
            "D",
            "South-East",
            (
                midx,
                miny,
                maxx,
                midy,
            ),
        ),
    ]

    for (
        tile_code,
        tile_name,
        bounds,
    ) in tiles:

        draw_tile(
            edges,
            code,
            locality,
            tile_code,
            tile_name,
            bounds,
        )


# ============================================================
# ZIP OUTPUT
# ============================================================

def create_zip():

    print()
    print("Creating ZIP archive...")

    with zipfile.ZipFile(
        ZIP_FILE,
        "w",
        zipfile.ZIP_DEFLATED,
    ) as archive:

        for file in sorted(
            OUTPUT_DIR.glob("*.png")
        ):

            archive.write(
                file,
                arcname=file.name,
            )

    print(
        "ZIP created:",
        ZIP_FILE.resolve()
    )


# ============================================================
# MAIN
# ============================================================

def main():

    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    successful = []
    failed = []

    print()
    print("GREEN MADIPAKKAM")
    print("CUSTOM OSM STREET-SURVEY MAP GENERATOR")
    print()

    for code, locality, query in AREAS:

        try:

            process_locality(
                code,
                locality,
                query
            )

            successful.append(
                (code, locality)
            )

        except Exception as error:

            print()
            print(
                "FAILED:",
                code,
                locality
            )

            print(
                "Reason:",
                error
            )

            failed.append(
                (
                    code,
                    locality,
                    str(error),
                )
            )

        # Be considerate of public OSM/Nominatim infrastructure
        time.sleep(2)

    if successful:
        create_zip()

    print()
    print("=" * 70)
    print("FINISHED")
    print("=" * 70)

    print(
        "Localities completed:",
        len(successful),
        "/",
        len(AREAS),
    )

    print(
        "Map images:",
        len(successful) * 4
    )

    if failed:

        print()
        print("NEEDS MANUAL LOCATION FIX:")

        for (
            code,
            locality,
            reason,
        ) in failed:

            print(
                f"  {code} "
                f"{locality}"
            )

            print(
                f"     {reason}"
            )


if __name__ == "__main__":
    main()